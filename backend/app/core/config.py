from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings kept intentionally small during the foundation phase."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    app_env: str = "development"
    database_url: str = "postgresql://liminal:liminal@db:5432/liminal"
    raw_json_retention_days: int = 14
    combat_retention_days: int = 90
    daily_retention_days: int = 365
    coverage_retention_days: int = 365
    maintenance_run_retention_days: int = 30
    future_partition_months: int = 2
    history_tuning_mode: bool = True

    @property
    def debug(self) -> bool:
        return self.app_env.lower() == "development"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
