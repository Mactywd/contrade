from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    postgres_host: str = "postgres"
    postgres_port: int = 5432
    postgres_db: str = "contrade_casa"
    postgres_user: str = "contrade"
    postgres_password: str = "changeme"

    apify_api_token: str = ""

    openrouter_api_key: str = ""
    openrouter_model_primary: str = "nvidia/nemotron-3-ultra-550b-a55b:free"
    openrouter_model_fallback: str = "google/gemma-4-31b-it:free"
    openrouter_model_paid_fallback: str = "deepseek/deepseek-v4-flash"
    openrouter_batch_size: int = 20
    openrouter_requests_per_minute: int = 20
    openrouter_max_concurrency: int = 12
    openrouter_translation_batch_size: int = 8

    secret_key: str = "changeme"
    # Gate all user-facing routes (listings, contrade, media) behind auth.
    # Fail-closed until core/security.py::is_authorized is implemented (SSO).
    auth_enabled: bool = False
    cors_origins: str = "http://localhost:3000"

    media_root: str = "/app/media"
    media_url_prefix: str = "/media"

    @property
    def database_url(self) -> str:
        return (
            f"postgresql+asyncpg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",")]


settings = Settings()
