from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration, loaded from the environment or `.env`."""

    model_config = SettingsConfigDict(
        env_file=".env", extra="ignore", case_sensitive=False
    )

    app_env: str = "dev"
    log_level: str = "INFO"

    database_url: str = "postgresql+psycopg://shop:shop@localhost:5432/shop"
    redis_url: str = "redis://localhost:6379/0"

    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta"

    inbox_stream: str = "inbox_stream"
    outbox_stream: str = "outbox_stream"
    agent_jobs_stream: str = "agent_jobs_stream"
    stream_group: str = "core"

    data_encryption_key: str = ""
    default_shop_id: str = "shop_01"
    shop_config_file: str = ""

    telegram_bot_token: str = ""
    telegram_owner_chat_id: str = ""

    google_service_account_file: str = ""
    google_catalog_sheet_id: str = ""
    google_orders_sheet_id: str = ""

    batch_max_wait: float = 20.0
    batch_max_size: int = 10
    batch_close_poll: float = 0.5

    reply_window_hours: int = 24


settings = Settings()
