from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql://tutor_app:tutor_app@localhost:5432/tutor"
    migration_database_url: str = "postgresql://tutor_owner:tutor_owner@localhost:5432/tutor"
    run_migrations_on_startup: bool = True
    log_level: str = "INFO"
    public_origin: str = "https://localhost"
    # Chạy test/dev qua http: tắt cờ Secure và tiền tố __Host- của cookie
    cookie_secure: bool = True

    jwt_secret: str = "dev-insecure-secret-change-me-0123456789"
    access_token_minutes: int = 15
    refresh_token_days: int = 30
    register_max_per_ip_hour: int = 10

    qdrant_url: str = "http://localhost:6333"
    qdrant_api_key: str | None = None

    planner_url: str = "http://localhost:8001"
    planner_service_token: str = "dev-service-token"
    planner_webhook_secret: str = "dev-webhook-secret"

    openrouter_api_key: str = ""
    nvidia_api_key: str = ""
    openai_api_key: str = ""
    openrouter_deny_data_collection: bool = True
    llm_tutor: str = "mock"
    llm_cheap: str = "mock"
    embedding_model: str = "mock"
    embedding_dim: int = 384
    stt_model: str = "mock"
    tts_model: str = "mock"

    data_dir: str = "/data"
    run_workers: bool = True
    # Share of document-based Tutor answers scored for the Documents quality panel (cost control).
    answer_eval_sample_rate: float = 0.3


@lru_cache
def get_settings() -> Settings:
    return Settings()
