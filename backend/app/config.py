"""Central configuration, loaded from environment (.env)."""
import os
from pydantic import field_validator
from pydantic_settings import BaseSettings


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

    class Config:
        env_file = ".env"
        extra = "ignore"


settings = Settings()


def get_settings() -> Settings:
    return settings
