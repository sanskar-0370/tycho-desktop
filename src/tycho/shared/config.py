from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class TychoSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    telegram_bot_token: str = Field(default="", repr=False)
    telegram_allowed_user_ids: str = Field(default="", repr=False)

    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_default_model: str = "gemma4:e2b"
    ollama_coder_model: str = "qwen2.5-coder"

    tycho_core_url: str = "http://127.0.0.1:8765"
    tycho_core_bind: str = "127.0.0.1"
    tycho_hands_free: bool = False
    tycho_voice_on_demand: bool = False
    gemini_api_key: str = Field(default="", repr=False)

    sqlite_db_path: str = "data/tycho_memory.db"
    log_level: str = "INFO"

    @property
    def allowed_user_ids(self) -> frozenset[int]:
        ids: set[int] = set()
        for raw in self.telegram_allowed_user_ids.split(","):
            cleaned = raw.strip()
            if cleaned:
                ids.add(int(cleaned))
        return frozenset(ids)
