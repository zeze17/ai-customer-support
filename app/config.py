from dotenv import load_dotenv
from pydantic_settings import BaseSettings, SettingsConfigDict

# Also load .env into os.environ so libraries like pydantic-ai find ANTHROPIC_API_KEY.
load_dotenv()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    google_client_id: str
    google_client_secret: str
    google_refresh_token: str

    database_url: str = ""
    anthropic_api_key: str = ""

    classifier_model: str = "anthropic:claude-haiku-5-5"
    agent_model: str = "anthropic:claude-sonnet-5-5"
    poll_interval_seconds: int = 30

    dashboard_username: str = "admin"
    dashboard_password: str = ""


settings = Settings()
