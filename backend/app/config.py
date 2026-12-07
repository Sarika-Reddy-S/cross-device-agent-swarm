"""Central configuration, loaded from environment (.env)."""
import os
from pathlib import Path
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_REPO_ROOT = Path(__file__).resolve().parents[2]
_BACKEND_DIR = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    app_env: str = "development"
    database_url: str = "sqlite:///./agent_swarm.db"

    mqtt_host: str = "localhost"
    mqtt_port: int = 1883

    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5"
    ollama_vision_model: str = "llava"

    camera_index: str = "auto"  # 'auto' or integer
    android_device_id: str = ""
    adb_path: str = ""  # explicit path to adb binary
    browser_headless: bool = True
    max_task_retries: int = 3
    demo_mode: bool = True

    model_config = SettingsConfigDict(
        env_file=(str(_REPO_ROOT / ".env"), str(_BACKEND_DIR / ".env"), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @field_validator("demo_mode", "browser_headless", mode="before")
    @classmethod
    def strip_bool_str(cls, v):
        if isinstance(v, str):
            v = v.strip().lower()
            if v in ("true", "1", "t", "yes", "y", "on"):
                return True
            if v in ("false", "0", "f", "no", "n", "off"):
                return False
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


settings = Settings()


def get_settings() -> Settings:
    return settings
