from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

TradingMode = Literal["dry_run", "paper_trading", "kis_virtual", "live_approval", "live_auto"]
KisEnv = Literal["virtual", "real", ""]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    # Environment & Paths
    PROJECT_ROOT: Path = Field(default_factory=lambda: Path(__file__).resolve().parent.parent)
    
    # Database
    DATABASE_URL: str = Field(default="sqlite+aiosqlite:///./dev.db")
    
    # Trading Mode & KIS Environment
    TRADING_MODE: TradingMode = Field(default="dry_run")
    KIS_ENV: KisEnv = Field(default="")
    
    # KIS API Credentials
    KIS_APP_KEY: SecretStr = Field(default="")
    KIS_APP_SECRET: SecretStr = Field(default="")
    KIS_ACCOUNT_NO: SecretStr = Field(default="")
    
    # Trading Parameters
    DAILY_LOSS_LIMIT: float = Field(default=-0.02, ge=-1.0, le=1.0)
    MAX_POSITION_WEIGHT: float = Field(default=0.10, ge=0.0, le=1.0)
    MAX_PORTFOLIO_STOCKS: int = Field(default=10, ge=1, le=100)
    
    # Logging
    LOG_LEVEL: str = Field(default="INFO")

    @model_validator(mode="after")
    def validate_trading_mode_and_kis_env(self) -> "Settings":
        """
        Fail-closed validation for TRADING_MODE and KIS_ENV consistency.
        Matrix:
        - dry_run: KIS_ENV in ('', 'virtual')
        - paper_trading: KIS_ENV in ('', 'virtual')
        - kis_virtual: KIS_ENV == 'virtual'
        - live_approval: KIS_ENV == 'real'
        - live_auto: KIS_ENV == 'real'
        """
        mode = self.TRADING_MODE
        env = self.KIS_ENV
        
        valid_matrix = {
            "dry_run": {"", "virtual"},
            "paper_trading": {"", "virtual"},
            "kis_virtual": {"virtual"},
            "live_approval": {"real"},
            "live_auto": {"real"},
        }
        
        allowed_envs = valid_matrix.get(mode, set())
        if env not in allowed_envs:
            raise ValueError(
                f"TRADING_MODE '{mode}' is incompatible with KIS_ENV '{env}'. "
                f"Allowed KIS_ENV values: {list(allowed_envs)}"
            )
            
        # Additional safety: live modes require actual credentials
        if mode in ("live_approval", "live_auto"):
            if (
                not self.KIS_APP_KEY.get_secret_value() 
                or not self.KIS_APP_SECRET.get_secret_value() 
                or not self.KIS_ACCOUNT_NO.get_secret_value()
            ):
                raise ValueError(
                    f"TRADING_MODE '{mode}' requires KIS_APP_KEY, KIS_APP_SECRET, and KIS_ACCOUNT_NO to be set."
                )
                
        return self


# Singleton instance
settings = Settings()
