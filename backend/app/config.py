"""Central configuration, loaded from environment (.env)."""
import os
import re
from pathlib import Path
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_REPO_ROOT = Path(__file__).resolve().parents[2]
_BACKEND_DIR = Path(__file__).resolve().parents[1]

VALID_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
VALID_DEPLOYMENT_MODES = ("combined", "master_only", "standalone")


class Settings(BaseSettings):
    app_env: str = "development"
    database_url: str = "sqlite:///./agent_swarm.db"
    deployment_mode: str = "combined"  # "combined" | "master_only" | "standalone"

    mqtt_host: str = "localhost"
    mqtt_port: int = 1883
    mqtt_strict: bool = False
    agent_id: str = ""
    mqtt_client_id: str = ""

    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5-coder:1.5b"
    ollama_vision_model: str = "llava"

    camera_index: str = "auto"  # 'auto' or integer
    android_device_id: str = ""
    adb_path: str = ""  # explicit path to adb binary
    tesseract_path: str = ""  # explicit path to tesseract binary
    browser_headless: bool = True
    max_task_retries: int = 3
    demo_mode: bool = False

    model_config = SettingsConfigDict(
        env_file=(str(_REPO_ROOT / ".env"), str(_BACKEND_DIR / ".env"), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @field_validator("demo_mode", "browser_headless", "mqtt_strict", mode="before")
    @classmethod
    def strip_bool_str(cls, v):
        if isinstance(v, str):
            v = v.strip().lower()
            if v in ("true", "1", "t", "yes", "y", "on"):
                return True
            if v in ("false", "0", "f", "no", "n", "off"):
                return False
        return v

    @field_validator("deployment_mode", mode="before")
    @classmethod
    def validate_deployment_mode(cls, v):
        if isinstance(v, str):
            normalized = v.strip().lower().replace("-", "_")
            if normalized in VALID_DEPLOYMENT_MODES:
                return normalized
        raise ValueError(
            f"deployment_mode must be one of {VALID_DEPLOYMENT_MODES}, got {v!r}"
        )

    @field_validator("mqtt_host")
    @classmethod
    def validate_mqtt_host(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("mqtt_host must not be empty")
        return v

    @field_validator("agent_id", "mqtt_client_id")
    @classmethod
    def validate_optional_identifier(cls, v: str, info) -> str:
        v = v.strip()
        if not v:
            return ""
        if not VALID_IDENTIFIER_RE.match(v):
            raise ValueError(
                f"{info.field_name} must match {VALID_IDENTIFIER_RE.pattern}, got {v!r}"
            )
        return v

    @field_validator("mqtt_port")
    @classmethod
    def validate_mqtt_port(cls, v: int) -> int:
        if not (1 <= v <= 65535):
            raise ValueError(f"mqtt_port must be between 1 and 65535, got {v}")
        return v

    @field_validator("max_task_retries")
    @classmethod
    def validate_retries(cls, v: int) -> int:
        if v < 0:
            raise ValueError(f"max_task_retries must be >= 0, got {v}")
        return v

    @field_validator("ollama_base_url")
    @classmethod
    def validate_ollama_url(cls, v: str) -> str:
        v = v.strip().rstrip("/")
        if v and not (v.startswith("http://") or v.startswith("https://")):
            raise ValueError(f"ollama_base_url must start with http:// or https://, got {v!r}")
        return v

    def get_camera_index(self) -> int | None:
        """Returns resolved camera index. 'auto' probes for a working camera."""
        if self.camera_index == "auto":
            return None  # let auto-detection handle it
        try:
            return int(self.camera_index)
        except (ValueError, TypeError):
            return None

    def get_adb_path(self) -> str | None:
        """Returns resolved ADB binary path."""
        if self.adb_path and os.path.isfile(self.adb_path):
            return self.adb_path
        import shutil
        found = shutil.which("adb")
        if found:
            return found
        # Check common Windows locations
        for candidate in [
            os.path.expandvars(r"%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe"),
            os.path.expandvars(r"%USERPROFILE%\AppData\Local\Android\Sdk\platform-tools\adb.exe"),
            r"C:\platform-tools\adb.exe",
        ]:
            if os.path.isfile(candidate):
                return candidate
        return None

    def get_tesseract_path(self) -> str | None:
        """Returns resolved Tesseract OCR binary path if installed."""
        if self.tesseract_path and os.path.isfile(self.tesseract_path):
            return self.tesseract_path
        env_tess = os.environ.get("TESSERACT_PATH", "").strip()
        if env_tess and os.path.isfile(env_tess):
            return env_tess
        import shutil
        found = shutil.which("tesseract")
        if found:
            return found
        for candidate in [
            r"C:\Program Files\Tesseract-OCR\tesseract.exe",
            r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe"),
        ]:
            if os.path.isfile(candidate):
                return candidate
        return None


settings = Settings()


def get_settings() -> Settings:
    return settings
