"""Application configuration — all settings from environment."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "JobDiscoveryPlatform"
    app_env: str = "development"
    debug: bool = True
    secret_key: str = "change-me"

    use_sqlite: bool = True  # Local dev without Docker/PostgreSQL

    database_url: str = "sqlite+aiosqlite:///./data/jobscout.db"
    database_url_sync: str = "sqlite:///./data/jobscout.db"

    @property
    def resolved_database_url(self) -> str:
        url = self.database_url
        if url.startswith("sqlite"):
            root = Path(__file__).resolve().parents[2]
            db_path = root / "data" / "jobscout.db"
            db_path.parent.mkdir(parents=True, exist_ok=True)
            return f"sqlite+aiosqlite:///{db_path.as_posix()}"
        return url

    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/1"
    celery_result_backend: str = "redis://localhost:6379/2"

    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.2"
    ollama_embed_model: str = "nomic-embed-text"

    match_recommend_threshold: float = 75.0
    match_auto_apply_threshold: float = 85.0
    match_alert_threshold: float = 90.0

    scrape_rate_limit_seconds: float = 2.0
    scrape_max_retries: int = 3
    scrape_concurrent_browsers: int = 2
    playwright_headless: bool = True
    playwright_storage_state_path: str = "./data/browser_state.json"

    user_name: str = "Your Name"
    user_email: str = "your.email@example.com"
    user_phone: str = ""
    user_linkedin: str = ""
    user_github: str = ""
    user_location: str = "India"
    user_prefer_locations: str = "India,Remote,Bangalore,Hyderabad,Pune,Mumbai,Delhi NCR"

    resume_dir: Path = Path("./data/resumes")

    @property
    def resume_dir_path(self) -> Path:
        root = Path(__file__).resolve().parents[2]
        p = Path(self.resume_dir)
        return p if p.is_absolute() else (root / p).resolve()

    alert_email_enabled: bool = False
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    alert_to_email: str = ""

    telegram_enabled: bool = False
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    discord_enabled: bool = False
    discord_webhook_url: str = ""

    auto_apply_enabled: bool = False
    auto_apply_dry_run: bool = True
    max_applications_per_day: int = 10
    use_celery: bool = False  # Set true when Redis + worker are running

    # Target job titles for discovery
    target_titles: list[str] = Field(default=[
        "AI Engineer", "ML Engineer", "Machine Learning Engineer",
        "Deep Learning Engineer", "Data Scientist", "GenAI Engineer",
        "Generative AI Engineer", "Computer Vision Engineer", "NLP Engineer",
        "Research Intern", "AI Intern", "ML Intern", "Data Analyst",
        "Software Engineer", "Applied Scientist", "MLOps Engineer",
    ])

    target_skills: list[str] = Field(default=[
        "Python", "Machine Learning", "Deep Learning", "CNN",
        "RAG", "LLM", "LLMs", "Data Science", "PyTorch", "TensorFlow",
        "scikit-learn", "NLP", "Computer Vision", "Transformers",
        "LangChain", "Vector Database", "Fine-tuning", "Hugging Face",
    ])

    @property
    def preferred_locations(self) -> list[str]:
        return [loc.strip() for loc in self.user_prefer_locations.split(",") if loc.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
