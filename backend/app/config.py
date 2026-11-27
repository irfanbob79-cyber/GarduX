from pathlib import Path
from cryptography.fernet import Fernet
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent.parent
ENV_FILE = BASE_DIR / ".env"
SECRET_FALLBACK_FILE = BASE_DIR / "data" / ".app_secret"


def _load_or_generate_secret(configured_secret: str) -> str:
    if configured_secret:
        return configured_secret
    SECRET_FALLBACK_FILE.parent.mkdir(parents=True, exist_ok=True)
    if SECRET_FALLBACK_FILE.exists():
        stored = SECRET_FALLBACK_FILE.read_text(encoding="utf-8").strip()
        if stored:
            return stored
    new_secret = Fernet.generate_key().decode("utf-8")
    SECRET_FALLBACK_FILE.write_text(new_secret, encoding="utf-8")
    return new_secret


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    GARDUX_HOST: str = "0.0.0.0"
    GARDUX_PORT: int = 8440
    GARDUX_DB_PATH: str = str(BASE_DIR / "data" / "gardux.db")
    GARDUX_DEMO_MODE: bool = False
    APP_SECRET: str = ""
    GARDUX_AGENT_URL: str = ""
    GARDUX_AGENT_KEY: str = ""

    def get_app_secret(self) -> str:
        if not self.APP_SECRET:
            self.APP_SECRET = _load_or_generate_secret("")
        return self.APP_SECRET


settings = Settings()
settings.get_app_secret()
