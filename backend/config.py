"""
Centralized configuration management for K-Stock Quant Auto-Trading system.
"""
from enum import Enum
from pathlib import Path
from typing import Any

try:
    from pydantic_settings import BaseSettings
except ImportError:
    from pydantic import BaseSettings  # type: ignore

from pydantic import Field, SecretStr, model_validator


class TradingMode(str, Enum):
    DRY_RUN = "dry_run"
    PAPER_TRADING = "paper_trading"
    KIS_VIRTUAL = "kis_virtual"
    LIVE_APPROVAL = "live_approval"
    LIVE_AUTO = "live_auto"


class KisEnv(str, Enum):
    VIRTUAL = "virtual"
    REAL = "real"
    NONE = ""


EXPECTED_KIS_ENV = {
    TradingMode.DRY_RUN: KisEnv.NONE,
    TradingMode.PAPER_TRADING: KisEnv.NONE,
    TradingMode.KIS_VIRTUAL: KisEnv.VIRTUAL,
    TradingMode.LIVE_APPROVAL: KisEnv.REAL,
    TradingMode.LIVE_AUTO: KisEnv.REAL,
}


class Settings(BaseSettings):
    PROJECT_ROOT: Path = Field(default_factory=lambda: Path(__file__).resolve().parent.parent)
    DATABASE_URL: str = Field(default="sqlite+aiosqlite:///./trading.db")
    
    TRADING_MODE: TradingMode = Field(default=TradingMode.DRY_RUN)
    KIS_ENV: KisEnv = Field(default=KisEnv.NONE)
    
    KIS_APP_KEY: SecretStr = Field(default="")
    KIS_APP_SECRET: SecretStr = Field(default="")
    KIS_ACCOUNT_NO: SecretStr = Field(default="")
    KIS_ACCOUNT_PASSWORD: SecretStr = Field(default="")
    
    DAILY_LOSS_LIMIT: float = Field(default=-0.02, ge=-1.0, le=1.0)
    MAX_POSITION_WEIGHT: float = Field(default=0.10, ge=0.0, le=1.0)
    MAX_PORTFOLIO_ITEMS: int = Field(default=10, ge=1, le=100)
    
    LOG_LEVEL: str = Field(default="INFO")
    TZ: str = Field(default="Asia/Seoul")

    model_config = {
        "env_file": ".env",
        "env_file_encoding": "utf-8",
        "case_sensitive": True,
        "extra": "ignore",
    }

    @model_validator(mode="after")
    def validate_trading_mode_and_env(self) -> "Settings":
        # 1. TRADING_MODE and KIS_ENV matrix validation
        expected_env = EXPECTED_KIS_ENV.get(self.TRADING_MODE)
        if expected_env is not None and self.KIS_ENV != expected_env:
            raise ValueError(
                f"TRADING_MODE '{self.TRADING_MODE.value}' strictly requires KIS_ENV '{expected_env.value}' but got '{self.KIS_ENV.value}'"
            )

        # 2. Active trading modes require KIS credentials
        active_modes = {
            TradingMode.KIS_VIRTUAL,
            TradingMode.LIVE_APPROVAL,
            TradingMode.LIVE_AUTO,
        }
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
    """Returns the singleton Settings instance."""
    return settings
