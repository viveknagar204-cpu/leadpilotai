from functools import lru_cache

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

INSECURE_DEFAULT_KEY = "dev-insecure-change-me-dev-insecure-change-me"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "development"  # development | test | production
    database_url: str = "postgresql+psycopg://leadpilot:leadpilot@localhost:5432/leadpilot"
    secret_key: str = INSECURE_DEFAULT_KEY
    access_token_minutes: int = 15
    refresh_token_days: int = 14
    cors_origins: str = "http://localhost:3000"
    cookie_secure: bool = False
    rate_limit_enabled: bool = True
    auth_rate_limit_per_minute: int = 10
    max_import_rows: int = 20000
    max_import_bytes: int = 10_000_000
    allow_open_registration: bool = True
    redis_url: str = "redis://localhost:6379/0"
    celery_eager: bool = True  # run jobs inline; set false in production to use the Celery worker
    freshness_days: int = 180
    sentry_dsn: str = ""
    rate_limit_backend: str = "memory"  # memory | redis
    log_level: str = "INFO"
    public_base_url: str = "http://localhost:3000"  # used for unsubscribe links
    whatsapp_graph_url: str = "https://graph.facebook.com/v21.0"
    google_places_url: str = "https://places.googleapis.com/v1/places:searchText"

    @model_validator(mode="after")
    def _check_production(self):
        # Hosts such as Render/Heroku hand out postgres:// or postgresql:// URLs; SQLAlchemy needs the psycopg driver named.
        for prefix in ("postgres://", "postgresql://"):
            if self.database_url.startswith(prefix):
                self.database_url = "postgresql+psycopg://" + self.database_url[len(prefix):]
        if self.app_env == "production":
            if self.secret_key == INSECURE_DEFAULT_KEY or len(self.secret_key) < 32:
                raise ValueError("SECRET_KEY must be set to a random value of 32+ chars in production")
            if not self.cookie_secure:
                raise ValueError("COOKIE_SECURE must be true in production")
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
