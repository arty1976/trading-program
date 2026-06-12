"""
Centralized configuration management for K-Stock Quant Auto-Trading system.
Loads environment variables, validates trading modes, and ensures fail-closed safety.
"""

from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    System settings loaded from environment variables and .env file.
    Implements fail-closed validation for trading modes and KIS environment matrix.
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
    ] = Field(default="dry_run", description="Current trading operation mode")
    
    KIS_ENV: Literal["virtual", "real", ""] = Field(
        default="", description="KIS API environment target"
    )

    # --- Database ---
    DATABASE_URL: str = Field(
        default="sqlite+aiosqlite:///./trading.db",
        description="Async SQLAlchemy database connection string"
    )

    # --- KIS API Credentials (Secrets) ---
    KIS_APP_KEY: SecretStr = Field(default="", description="KIS API App Key")
    KIS_APP_SECRET: SecretStr = Field(default="", description="KIS API App Secret")
    KIS_ACCOUNT_NO: SecretStr = Field(default="", description="KIS Account Number")
    KIS_ACCOUNT_PASSWORD: SecretStr = Field(default="", description="KIS Account Password")

    # --- Trading Parameters ---
    DAILY_LOSS_LIMIT: float = Field(
        default=-0.02, 
        ge=-1.0, 
        le=1.0, 
        description="Maximum daily loss limit as a fraction (e.g., -0.02 for -2%)"
    )
    MAX_POSITION_WEIGHT: float = Field(
        default=0.1, 
        ge=0.0, 
        le=1.0, 
        description="Maximum weight of a single position in the portfolio"
    )
    MAX_PORTFOLIO_ITEMS: int = Field(
        default=10, 
        ge=1, 
        le=100, 
        description="Maximum number of items in the portfolio"
    )

    # --- System & Logging ---
    LOG_LEVEL: str = Field(default="INFO", description="Logging level")
    TZ: str = Field(default="Asia/Seoul", description="System timezone")

    @model_validator(mode="after")
    def validate_mode_env_matrix_and_secrets(self) -> "Settings":
        """
        Validates the TRADING_MODE and KIS_ENV matrix (Design Spec §5.3).
        Enforces fail-closed if required secrets are missing for active trading modes.
        """
        matrix = {
            "dry_run": "",
            "paper_trading": "",
            "kis_virtual": "virtual",
            "live_approval": "real",
            "live_auto": "real",
        }
        
        expected_env = matrix.get(self.TRADING_MODE)
        if expected_env is not None and self.KIS_ENV != expected_env:
            raise ValueError(
                f"TRADING_MODE '{self.TRADING_MODE}' strictly requires "
                f"KIS_ENV='{expected_env}', but got KIS_ENV='{self.KIS_ENV}'. "
                f"System halted (fail-closed)."
            )

        # Validate required secrets for modes that interact with KIS API
        if self.TRADING_MODE in ("kis_virtual", "live_approval", "live_auto"):
            if not self.KIS_APP_KEY.get_secret_value():
                raise ValueError(f"KIS_APP_KEY is required for TRADING_MODE '{self.TRADING_MODE}'")
            if not self.KIS_APP_SECRET.get_secret_value():
                raise ValueError(f"KIS_APP_SECRET is required for TRADING_MODE '{self.TRADING_MODE}'")
            if not self.KIS_ACCOUNT_NO.get_secret_value():
                raise ValueError(f"KIS_ACCOUNT_NO is required for TRADING_MODE '{self.TRADING_MODE}'")

        # Validate account password for live modes
        if self.TRADING_MODE in ("live_approval", "live_auto"):
            if not self.KIS_ACCOUNT_PASSWORD.get_secret_value():
                raise ValueError(
                    f"KIS_ACCOUNT_PASSWORD is required for live trading mode '{self.TRADING_MODE}'"
                )

        return self


# Singleton instance for global access
settings = Settings()

def get_settings() -> Settings:
    """Returns the singleton settings instance."""
    return settings
