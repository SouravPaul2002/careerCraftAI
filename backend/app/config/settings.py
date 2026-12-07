import os
import sys

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # App settings (defaults are used if not set in .env)
    APP_NAME: str = "CareerCraft AI"
    DEBUG: bool = True
    FRONTEND_URL: str = "http://localhost:3000"
    CORS_ORIGINS: str = ""
    CORS_ALLOW_ORIGIN_REGEX: str = r"^https://([a-zA-Z0-9-]+\.)*vercel\.app$|^http://localhost:(3000|5173)$"

    # PostgreSQL database connection string
    DATABASE_URL: str = "postgresql://postgres:postgres@localhost:5432/careercraft_ai"

    # JWT authentication settings (override SECRET_KEY in .env)
    SECRET_KEY: str = "dev-secret-key-please-override-in-env-file-32chars"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60

    # Encryption key for OAuth tokens stored in the database
    TOKEN_ENCRYPTION_KEY: str = ""

    # Google OAuth 2.0 settings (set in .env)
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    GOOGLE_REDIRECT_URI: str = "http://localhost:8000/api/integrations/google/callback"

    # GitHub OAuth App settings (set in .env)
    GITHUB_CLIENT_ID: str = ""
    GITHUB_CLIENT_SECRET: str = ""
    GITHUB_REDIRECT_URI: str = "http://localhost:8000/api/integrations/github/callback"

    # Local Ollama server URL
    OLLAMA_BASE_URL: str = "http://localhost:11434"

    # Groq Cloud API settings
    GROQ_API_KEY: str = ""
    GROQ_MODEL: str = "qwen/qwen3.8-27b"

    # Google Gemini API settings
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-2.5-flash"

    # LLM provider: 'auto', 'gemini', 'groq', 'ollama'
    LLM_PROVIDER: str = "auto"

    # Hugging Face Inference API Embeddings (replaces local model in production)
    HF_TOKEN: str = ""
    HF_EMBEDDING_MODEL: str = "sentence-transformers/all-MiniLM-L6-v2"

    # LangSmith Observability & Tracing
    LANGSMITH_TRACING: str = "false"
    LANGSMITH_ENDPOINT: str = "https://api.smith.langchain.com"
    LANGSMITH_API_KEY: str = ""
    LANGSMITH_PROJECT: str = "careercraftAI"

    # Optional custom path for ChromaDB persistence
    CHROMA_PERSIST_DIR: str = ""

    # Tell Pydantic to read values from the .env file
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()


def configure_langsmith_env(cfg: Settings = settings) -> None:
    """Export LangSmith settings to os.environ so LangChain/LangGraph tracing activates."""
    if cfg.LANGSMITH_TRACING.strip().lower() == "true" and cfg.LANGSMITH_API_KEY.strip():
        os.environ.setdefault("LANGSMITH_TRACING", "true")
        os.environ.setdefault("LANGCHAIN_TRACING_V2", "true")
        if cfg.LANGSMITH_ENDPOINT.strip():
            os.environ.setdefault("LANGSMITH_ENDPOINT", cfg.LANGSMITH_ENDPOINT.strip())
            os.environ.setdefault("LANGCHAIN_ENDPOINT", cfg.LANGSMITH_ENDPOINT.strip())
        os.environ.setdefault("LANGSMITH_API_KEY", cfg.LANGSMITH_API_KEY.strip())
        os.environ.setdefault("LANGCHAIN_API_KEY", cfg.LANGSMITH_API_KEY.strip())
        if cfg.LANGSMITH_PROJECT.strip():
            os.environ.setdefault("LANGSMITH_PROJECT", cfg.LANGSMITH_PROJECT.strip())
            os.environ.setdefault("LANGCHAIN_PROJECT", cfg.LANGSMITH_PROJECT.strip())


if "pytest" not in sys.modules:
    configure_langsmith_env(settings)
