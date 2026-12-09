from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql://planner_app:planner_app@localhost:5432/planner"
    migration_database_url: str = "postgresql://planner_owner:planner_owner@localhost:5432/planner"
    run_migrations_on_startup: bool = True
    log_level: str = "INFO"

    service_token: str = "dev-service-token"
    webhook_secret: str = "dev-webhook-secret"
    tutor_webhook_url: str = "http://localhost:8000/internal/v1/planner-events"

    qdrant_url: str = "http://localhost:6333"
    qdrant_api_key: str | None = None

    openrouter_api_key: str = ""
    nvidia_api_key: str = ""
    openai_api_key: str = ""
    openrouter_deny_data_collection: bool = True
    llm_planner: str = "mock"
    embedding_model: str = "mock"
    embedding_dim: int = 384

    run_workers: bool = True


@lru_cache
def get_settings() -> Settings:
    return Settings()
