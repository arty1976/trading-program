"""
Centralized configuration management for K-Stock Quant Auto-Trading system.
Loads environment variables, validates trading modes, and provides typed access.
"""

from typing import Literal, Optional
from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    System settings loaded from environment variables and .env file.
    Implements fail-closed validation matrix according to design §5.3.
    """
    
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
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

    # --- Trading Parameters ---
    # DAILY_LOSS_LIMIT allows negative values (e.g., -0.02 for -2%)
    DAILY_LOSS_LIMIT: float = Field(default=-0.02, ge=-1.0, le=1.0)
    MAX_POSITION_WEIGHT: float = Field(default=0.1, ge=0.0, le=1.0)
    
    # --- Logging ---
    LOG_LEVEL: str = "INFO"

    @model_validator(mode="after")
    def validate_trading_matrix(self) -> "Settings":
        """
        Validates the TRADING_MODE and KIS_ENV matrix (§5.3).
        Fail-closed: raises ValueError if required keys are missing or environment mismatches.
        """
        mode = self.TRADING_MODE
        env = self.KIS_ENV
        
        required_keys = {
            "KIS_APP_KEY": self.KIS_APP_KEY,
            "KIS_APP_SECRET": self.KIS_APP_SECRET,
            "KIS_ACCOUNT_NO": self.KIS_ACCOUNT_NO,
            "KIS_ACCOUNT_PASSWORD": self.KIS_ACCOUNT_PASSWORD,
        }
        
        if mode in ("live_approval", "live_auto"):
            if env != "real":
                raise ValueError(
                    f"TRADING_MODE '{mode}' strictly requires KIS_ENV='real' but got '{env}'"
                )
            for key, val in required_keys.items():
                if not val:
                    raise ValueError(f"{key} is required")
                    
        elif mode == "kis_virtual":
            if env != "virtual":
                raise ValueError(
                    f"TRADING_MODE '{mode}' strictly requires KIS_ENV='virtual' but got '{env}'"
                )
            for key, val in required_keys.items():
                if not val:
                    raise ValueError(f"{key} is required")
                    
        return self


# Singleton instance
settings = Settings()


def get_settings() -> Settings:
    """Returns the singleton Settings instance."""
    return settings
