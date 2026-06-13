"""
Centralized configuration management for K-Stock Quant Auto-Trading system.
Loads environment variables from .env and provides typed access with validation.
"""
from typing import Literal, Optional
from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    System settings loaded from environment variables and .env file.
    Implements fail-closed validation matrix for trading modes and KIS environments.
    """
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=True,
    )

    # --- Trading Mode & Environment ---
    TRADING_MODE: Literal[
        "dry_run", "paper_trading", "kis_virtual", "live_approval", "live_auto"
    ] = "dry_run"
    
    KIS_ENV: Literal["virtual", "real", ""] = ""

    # --- KIS API Credentials ---
    KIS_APP_KEY: Optional[str] = None
    KIS_APP_SECRET: Optional[str] = None
    KIS_ACCOUNT_NO: Optional[str] = None
    KIS_ACCOUNT_PASSWORD: Optional[str] = None

    # --- Database ---
    DATABASE_URL: str = "sqlite+aiosqlite:///./db/trading.db"

    # --- Risk & Trading Parameters ---
    # DAILY_LOSS_LIMIT is typically negative (e.g., -0.02 for -2%)
    DAILY_LOSS_LIMIT: float = Field(default=-0.02, ge=-1.0, le=1.0)
    MAX_POSITION_WEIGHT: float = Field(default=0.10, ge=0.0, le=1.0)
    MAX_PORTFOLIO_WEIGHT: float = Field(default=1.0, ge=0.0, le=1.0)
    
    # --- Logging ---
    LOG_LEVEL: str = "INFO"

    @model_validator(mode="after")
    def validate_trading_matrix(self) -> "Settings":
        """
        Validates the TRADING_MODE and KIS_ENV combination according to §5.3 matrix.
        Raises ValueError for invalid combinations or missing required keys.
        """
        mode = self.TRADING_MODE
        env = self.KIS_ENV

        if mode in ("live_approval", "live_auto"):
            if env != "real":
                raise ValueError(
                    f"TRADING_MODE '{mode}' strictly requires KIS_ENV='real' but got '{env}'"
                )
            for key in ("KIS_APP_KEY", "KIS_APP_SECRET", "KIS_ACCOUNT_NO", "KIS_ACCOUNT_PASSWORD"):
                if not getattr(self, key):
                    raise ValueError(f"{key} is required for TRADING_MODE '{mode}'")

        elif mode == "kis_virtual":
            if env not in ("virtual", ""):
                raise ValueError(
                    f"TRADING_MODE '{mode}' strictly requires KIS_ENV='virtual' or '' but got '{env}'"
                )
            for key in ("KIS_APP_KEY", "KIS_APP_SECRET", "KIS_ACCOUNT_NO", "KIS_ACCOUNT_PASSWORD"):
                if not getattr(self, key):
                    raise ValueError(f"{key} is required for TRADING_MODE '{mode}'")

        elif mode in ("dry_run", "paper_trading"):
            if env == "real":
                raise ValueError(
                    f"TRADING_MODE '{mode}' strictly requires KIS_ENV!='real' but got '{env}'"
                )

        return self


# Singleton instance
settings = Settings()


def get_settings() -> Settings:
    """Returns the singleton Settings instance."""
    return settings
