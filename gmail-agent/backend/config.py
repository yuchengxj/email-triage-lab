from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


ROOT_DIR = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    gmail_user_id: str = "me"
    gmail_provider: str = "mock"
    gws_command: str = "gws"
    gws_credentials_file: Path | None = Field(default=None)
    frontend_origin: str = "http://127.0.0.1:8080"

    llm_base_url: str = "http://localhost:8000/v1"
    llm_api_key: str = "no-key"
    llm_model: str = "Qwen/Qwen2.5-72B-Instruct"

    app_host: str = "0.0.0.0"
    app_port: int = 8080
    app_reload: bool = True
    sent_style_sample_limit: int = 50

    model_config = SettingsConfigDict(
        env_file=ROOT_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
