"""Application configuration via Pydantic Settings.

Reads `.env` from CWD by default. Anything secret (API tokens, DB passwords)
must come from environment — never hard-coded. Anything overridable at
runtime (risk limits, agent mode, active pairs) is *also* persisted in the
DB so the UI can change it; this file holds startup defaults only.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(REPO_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # ---- runtime ----
    app_env: Literal["local", "staging", "prod-paper"] = "local"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: Literal["json", "console"] = "json"
    tz: str = "Europe/London"

    # ---- ports ----
    fx_postgres_port: int = 5435
    fx_api_port: int = 8181
    fx_prometheus_port: int = 9091
    fx_grafana_port: int = 3003
    fx_loki_port: int = 3101
    fx_mlflow_port: int = 5003
    fx_vite_port: int = 5173

    # ---- database ----
    postgres_user: str = "fxagent"
    postgres_password: SecretStr = SecretStr("change-me")
    postgres_db: str = "fxagent"
    database_url: str = "postgresql+asyncpg://fxagent:change-me@localhost:5435/fxagent"
    database_url_sync: str = "postgresql+psycopg://fxagent:change-me@localhost:5435/fxagent"

    # ---- OANDA ----
    oanda_env: Literal["practice"] = "practice"   # type system refuses 'live'
    oanda_api_token: SecretStr = SecretStr("")
    oanda_account_id: str = ""
    oanda_api_url: str = "https://api-fxpractice.oanda.com"
    oanda_stream_url: str = "https://stream-fxpractice.oanda.com"

    # ---- FRED ----
    fred_api_key: SecretStr = SecretStr("")

    # ---- LLM / RAG ----
    ollama_host: str = "http://localhost:11434"
    ollama_llm_model: str = "llama3.1:8b"
    ollama_embed_model: str = "nomic-embed-text"
    rag_embed_model_local: str = "sentence-transformers/all-MiniLM-L6-v2"
    rag_index_path: Path = REPO_ROOT / "vector_store" / "cb_statements.faiss"
    rag_meta_path: Path = REPO_ROOT / "vector_store" / "cb_statements.meta.pkl"

    # ---- MLflow ----
    mlflow_tracking_uri: str = "http://localhost:5003"
    mlflow_experiment: str = "fx-agent"

    # ---- trading / risk defaults ----
    base_currency: Literal["GBP"] = "GBP"
    starting_capital_gbp: float = 250_000.0
    risk_per_trade_pct: float = 0.01           # 1%
    daily_drawdown_hard_pct: float = 0.02      # 2%
    monthly_drawdown_soft_pct: float = 0.05    # 5%
    monthly_drawdown_hard_pct: float = 0.10    # 10%
    default_pairs: str = "EUR_USD,GBP_USD,USD_JPY,USD_CHF,USD_CAD,AUD_USD,NZD_USD"

    # ---- agent loop ----
    agent_mode: Literal["supervised", "autonomous"] = "supervised"
    agent_loop_interval_s: int = 60
    agent_decision_timeout_s: int = 120
    # Which signal source the Signal agent uses.
    #   baseline_ai = baseline (carry+trend) + AI overlay (walk-forward retrained
    #                 LightGBM+MLP+isotonic + RAG hawkishness). Validated 2026-05-29
    #                 (Sharpe +0.19 vs baseline -0.01 net of costs).
    #   ensemble    = bare ml.predict_latest. Kept for fallback / comparison.
    signal_mode: Literal["baseline_ai", "ensemble"] = "baseline_ai"
    signal_ai_embargo_days: int = 5

    # ---- alerts ----
    telegram_bot_token: SecretStr = SecretStr("")
    telegram_chat_id: str = ""
    discord_webhook_url: SecretStr = SecretStr("")
    email_smtp_host: str = ""
    email_smtp_port: int = 587
    email_smtp_user: str = ""
    email_smtp_password: SecretStr = SecretStr("")
    email_from: str = ""
    email_daily_summary_to: str = ""

    # ---- hardware ----
    fx_use_cuda: bool = False
    torch_num_threads: int = 8

    # ---- prefect ----
    prefect_api_url: str = ""
    prefect_home: Path = REPO_ROOT / ".prefect"

    # =====================================================================
    # validators / derived
    # =====================================================================
    @field_validator("oanda_env")
    @classmethod
    def _refuse_live(cls, v: str) -> str:
        # Belt-and-braces — also blocked at the type level above, but in case
        # env injects something exotic we refuse here too.
        if v.lower() != "practice":
            raise ValueError(
                "OANDA_ENV must be 'practice'. fx-agent refuses to run "
                "against a live OANDA account."
            )
        return v

    @field_validator(
        "risk_per_trade_pct",
        "daily_drawdown_hard_pct",
        "monthly_drawdown_soft_pct",
        "monthly_drawdown_hard_pct",
    )
    @classmethod
    def _pct_in_unit_interval(cls, v: float) -> float:
        if not 0 < v < 1:
            raise ValueError(f"risk pct must be in (0,1), got {v}")
        return v

    @property
    def active_pairs(self) -> list[str]:
        return [p.strip().upper() for p in self.default_pairs.split(",") if p.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Singleton accessor. lru_cache means subsequent calls are free."""
    return Settings()
