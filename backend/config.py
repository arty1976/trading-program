"""
Centralized configuration management for K-Stock Quant Auto-Trading system.
Loads environment variables, validates trading modes, and ensures fail-closed safety.
"""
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
        extra="ignore",
    )

    PROJECT_ROOT: Path = Field(default_factory=lambda: Path(__file__).resolve().parent.parent)
    DATABASE_URL: str = Field(default="sqlite+aiosqlite:///./trading.db")
    
    TRADING_MODE: TradingMode = Field(default="dry_run")
    KIS_ENV: KisEnv = Field(default="")
    
    KIS_APP_KEY: SecretStr = Field(default="")
    KIS_APP_SECRET: SecretStr = Field(default="")
    KIS_ACCOUNT_NO: SecretStr = Field(default="")
    KIS_ACCOUNT_PASSWORD: SecretStr = Field(default="")
    
    DAILY_LOSS_LIMIT: float = Field(default=-0.02, ge=-1.0, le=1.0)
    MAX_POSITION_WEIGHT: float = Field(default=0.10, ge=0.0, le=1.0)
    MAX_PORTFOLIO_ITEMS: int = Field(default=10, ge=1, le=100)
    
    LOG_LEVEL: str = Field(default="INFO")
    TZ: str = Field(default="Asia/Seoul")

    @model_validator(mode="after")
    def validate_trading_env(self) -> "Settings":
        expected_env_map = {
            "dry_run": "",
            "paper_trading": "",
            "kis_virtual": "virtual",
            "live_approval": "real",
            "live_auto": "real",
        }
        
        expected_env = expected_env_map[self.TRADING_MODE]
        if self.KIS_ENV != expected_env:
            raise ValueError(
                f"TRADING_MODE '{self.TRADING_MODE}' strictly requires KIS_ENV '{expected_env}' but got '{self.KIS_ENV}'"
            )
            
        active_modes = {"kis_virtual", "live_approval", "live_auto"}
        if self.TRADING_MODE in active_modes:
            if not self.KIS_APP_KEY.get_secret_value():
                raise ValueError("KIS_APP_KEY is required")
            if not self.KIS_APP_SECRET.get_secret_value():
                raise ValueError("KIS_APP_SECRET is required")
            if not self.KIS_ACCOUNT_NO.get_secret_value():
                raise ValueError("KIS_ACCOUNT_NO is required")
            if not self.KIS_ACCOUNT_PASSWORD.get_secret_value():
                raise ValueError("KIS_ACCOUNT_PASSWORD is required")
                
        return self


settings = Settings()


def get_settings() -> Settings:
    return settings
