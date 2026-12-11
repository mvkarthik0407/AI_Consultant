"""Configuration for Task 1: Knowledge Brain service."""

from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


ROOT_DIR = Path(__file__).resolve().parents[2]
TASK1_DIR = Path(__file__).resolve().parents[1]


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

    knowledge_brain_host: str = "127.0.0.1"
    knowledge_brain_port: int = 8001

    kb_db_path: str = str(ROOT_DIR / "data" / "knowledge_brain.db")
    kb_assets_dir: str = str(ROOT_DIR / "data" / "assets")
    kb_sitemap_url: str = "https://support.brilliantdirectories.com/support/sitemap.xml"
    kb_embedding_backend: str = "auto"  # auto | fastembed | tfidf_svd
    kb_crawl_concurrency: int = 2
    kb_crawl_delay_sec: float = 0.75
    kb_request_timeout_sec: float = 20.0
    kb_max_retries: int = 3
    kb_daily_sync_enabled: bool = True
    kb_daily_sync_hour: int = 2
    kb_min_retrieval_score: float = 0.12
    kb_chunk_max_chars: int = 1100
    kb_chunk_overlap_chars: int = 150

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
