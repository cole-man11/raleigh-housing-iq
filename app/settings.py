from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    postgres_url: str = "postgresql://housing:housing@localhost:5432/housing_iq"
    redis_url: str = "redis://localhost:6379"
    anthropic_api_key: str = ""

    signal_score_threshold_undervalued: float = 0.07
    signal_score_threshold_stale_dom_multiplier: float = 1.75

    data_dir: str = "/data"
    models_dir: str = "/models"


settings = Settings()
