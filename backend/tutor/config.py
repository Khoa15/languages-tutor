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

    # --- Vision LLM: read images in documents (charts, tables, scanned pages) ---
    # Default for users who never opened the setting: local (the image never leaves the server).
    vision_default_provider: str = "local"  # local | openrouter | openai | nim | mock
    # Local OpenAI-compatible endpoints a user may pick (Ollama/vLLM/LM Studio), comma separated.
    # Operator-controlled on purpose: a user-typed URL would let anyone make tutor-api call internal hosts.
    vision_local_endpoints: str = "http://ollama:11434/v1"
    vision_local_model: str = "qwen2.5vl:7b"
    vision_openrouter_model: str = "qwen/qwen2.5-vl-72b-instruct"
    vision_openai_model: str = "gpt-4.1-mini"
    vision_nim_model: str = "meta/llama-3.2-11b-vision-instruct"
    vision_timeout_s: float = 180.0
    vision_concurrency: int = 2
    vision_doc_budget_s: int = 1800  # per document; images left after this stay "not read"
    # Key for encrypting secrets users save (their own cloud API keys). Empty: derived from JWT_SECRET.
    settings_encryption_key: str = ""

    data_dir: str = "/data"
    run_workers: bool = True
    # Share of document-based Tutor answers scored for the Documents quality panel (cost control).
    answer_eval_sample_rate: float = 0.3


@lru_cache
def get_settings() -> Settings:
    return Settings()
