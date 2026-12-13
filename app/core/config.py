from typing import Literal

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "development"
    secret_key: str
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 7

    frontend_url: str = "http://localhost:8080"
    smtp_host: str = "mailpit"
    smtp_port: int = 1025
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_starttls: bool = False
    smtp_from: str = "StudyAI <noreply@studyai.local>"
    telegram_bot_username: str = ""
    telegram_backend_secret: str = ""
    telegram_bot_token: SecretStr = SecretStr("")

    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = "lectureai"
    postgres_user: str = "lectureai"
    postgres_password: str

    redis_url: str = "redis://localhost:6379/0"

    minio_endpoint: str = "localhost:9000"
    minio_access_key: str
    minio_secret_key: str
    minio_bucket: str = "lectures"
    minio_secure: bool = False

    llm_provider: Literal["qwen", "deepseek"] = "qwen"
    llm_api_key: str = ""
    llm_api_base: str = "https://token-plan.maas.qwencloudapi.com/compatible-mode/v1"
    llm_model: str = "qwen3.8-flash"
    llm_max_tokens: int = 4096
    max_images_per_request: int = 10
    deepseek_api_key: str = ""
    deepseek_document_purpose: Literal[
        "text_recognition", "rich_layout_recognition"
    ] = "rich_layout_recognition"

    @model_validator(mode="after")
    def validate_llm_credentials(self) -> "Settings":
        if self.llm_provider == "deepseek":
            if not self.deepseek_api_key.strip():
                raise ValueError("DEEPSEEK_API_KEY is required for LLM_PROVIDER=deepseek")
        elif not self.llm_api_key.strip():
            raise ValueError("LLM_API_KEY is required for LLM_PROVIDER=qwen")
        return self

    @property
    def database_url(self) -> str:
        return (
            f"postgresql+asyncpg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def sync_database_url(self) -> str:
        return (
            f"postgresql+psycopg2://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )


settings = Settings()  # type: ignore[call-arg]
