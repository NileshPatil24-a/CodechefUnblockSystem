from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Application settings loaded from environment variables or .env file."""

    app_name: str = "CodeChef Assessment Ops"
    database_url: str = f"sqlite:///{(BASE_DIR / 'codechef_ops.db').as_posix()}"
    whatsapp_gateway_url: str = "http://127.0.0.1:3001"

    codechef_mode: str = "mock"  # "mock" or "live"
    codechef_headless: bool = False
    codechef_chrome_user_data_dir: str = str(BASE_DIR / "playwright_profiles" / "default")
    codechef_cdp_url: str = ""
    codechef_timeout_ms: int = 20000

    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"

    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000"

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
