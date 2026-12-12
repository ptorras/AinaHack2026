"""Application settings, read from environment variables or src/backend/.env."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    llm_base_url: str = "https://hackathon-api.applied-intelligence.bsc.es/v1"
    llm_model: str = "prelude-9b"
    llm_api_key: str = ""
    llm_extraction_model: str = ""
    # Keep validated fill-panel answers (mapping, field help, overview) in data/llm_cache.json so a
    # form seen before opens at once (#181). Their prompts are value-free. Delete the file to reset.
    llm_cache: bool = True
    # Search (D12, design/backend/search.md). An empty model switches that stage off.
    embedding_model: str = "qwen3-embedding"
    # Seconds for a query embedding (or a rerank) before falling back. The endpoint took ~10 s
    # per embedding on 2026-12-12; the cooldown in search/embeddings.py limits the cost of failures.
    embedding_timeout: float = 12.0
    decision_model: str = "catdecide-1"  # reuse / new / ask for vault keys (#86); empty: chat model
    rerank_model: str = "rerank"  # reorders the top 20 procedures; MRR 0.29 → 0.68 on natural queries
    # Local PII model for documents read into the vault (#156): runs on this machine, never an API.
    # Needs the `pii` extra; empty, or without it, only the identifier regexes redact.
    pii_model: str = "bardsai/eu-pii-anonimization-multilang-v2-preview"

    data_dir: Path = BACKEND_DIR / "../../data"
    gencat_dataset_url: str = "https://analisi.transparenciacatalunya.cat/resource/mpt8-vn6c.json"

    log_level: str = "INFO"  # for the app.* loggers, e.g. app.api: one line per model API call

    vault_idle_lock_minutes: int = 15
    consent_ttl_seconds: int = 300  # how long a fill approval stays redeemable (D6)
    # Development helpers such as /api/dev/vault/snapshots. Never enable outside a dev machine.
    dev_mode: bool = False
    cors_origins: str = "http://localhost:5173"  # comma-separated

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def data_path(self) -> Path:
        path = (BACKEND_DIR / self.data_dir).resolve() if not self.data_dir.is_absolute() else self.data_dir
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def catalogue_db_url(self) -> str:
        return f"sqlite:///{self.data_path / 'catalogue.sqlite'}"

    @property
    def app_db_url(self) -> str:
        """Vault, cases and audit log. Vault values are encrypted at field level (D9)."""
        return f"sqlite:///{self.data_path / 'app.sqlite'}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
