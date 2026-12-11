"""Configuration for Task 3: Meeting to Scope of Work service."""

from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


ROOT_DIR = Path(__file__).resolve().parents[2]
TASK3_DIR = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    anthropic_api_key: str = ""
    gemini_api_key: str = ""
    llm_provider: str = "auto"  # auto | anthropic | gemini | mock
    llm_mode: str = "auto"  # auto | live | mock
    claude_primary_model: str = "claude-sonnet-4-20250514"
    claude_fast_model: str = "claude-3-5-haiku-20241022"
    gemini_primary_model: str = "gemini-3.6-flash"
    gemini_fast_model: str = "gemini-3.5-flash-lite"

    meeting_scope_host: str = "127.0.0.1"
    meeting_scope_port: int = 8003
    knowledge_brain_url: str = "http://127.0.0.1:8001"

    scope_db_path: str = str(ROOT_DIR / "data" / "meeting_scope.db")
    scope_hourly_rate_usd: float = 125.0
    scope_currency: str = "USD"
    scope_tax_rate: float = 0.0
    kb_timeout_sec: float = 15.0

    @property
    def active_provider(self) -> str:
        if self.llm_mode == "mock" or self.llm_provider == "mock":
            return "mock"
        if self.llm_provider == "anthropic":
            return "anthropic" if self.anthropic_api_key else "mock"
        if self.llm_provider == "gemini":
            return "gemini" if self.gemini_api_key else "mock"
        if self.anthropic_api_key:
            return "anthropic"
        if self.gemini_api_key:
            return "gemini"
        return "mock"

    @property
    def is_live_llm(self) -> bool:
        return self.active_provider in ("anthropic", "gemini")


settings = Settings()
