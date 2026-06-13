"""
Centralized configuration management for K-Stock Quant Auto-Trading system.
Loads environment variables, validates trading modes and KIS environment matrix,
and provides typed access to all configuration values.
"""

from typing import Literal
from pydantic import AliasChoices, Field, model_validator

try:
    from pydantic_settings import BaseSettings
except ImportError:
    from pydantic import BaseSettings


class Settings(BaseSettings):
    """
    System settings loaded from environment variables and .env file.
    Implements fail-closed validation for trading modes and KIS environments.
    """
    
    # Trading & Environment Modes
    TRADING_MODE: Literal[
        'dry_run', 
        'paper_trading', 
        'kis_virtual', 
        'live_approval', 
        'live_auto'
    ] = 'dry_run'
    
    KIS_ENV: Literal['virtual', 'real', ''] = ''
    
    # KIS API Credentials (Secrets)
    KIS_APP_KEY: str | None = None
    KIS_APP_SECRET: str | None = None
    KIS_ACCOUNT_NO: str | None = None
    KIS_ACCOUNT_PASSWORD: str | None = None
    
    # Database
    DATABASE_URL: str = 'sqlite+aiosqlite:///./db/trading.db'
    
    # Risk Management Parameters
    # DAILY_LOSS_LIMIT allows negative values (e.g., -0.02 for -2%)
    DAILY_LOSS_LIMIT: float = Field(default=-0.02, ge=-1.0, le=1.0)
    MAX_POSITION_WEIGHT: float = Field(default=0.10, ge=0.0, le=1.0)
    MAX_PORTFOLIO_DRAWDOWN: float = Field(
        default=-0.10,
        ge=-1.0,
        le=1.0,
        validation_alias=AliasChoices("MAX_PORTFOLIO_DRAWDOWN", "MAX_DRAWDOWN_LIMIT"),
    )
    MAX_OPEN_POSITIONS: int = Field(default=10, ge=1, le=100)
    MAX_SECTOR_WEIGHT: float = Field(default=0.30, ge=0.0, le=1.0)
    MAX_THEME_WEIGHT: float = Field(default=0.35, ge=0.0, le=1.0)
    MIN_CASH_RATIO: float = Field(default=0.10, ge=0.0, le=1.0)
    MAX_LIQUIDITY_PARTICIPATION_RATE: float = Field(
        default=0.005,
        ge=0.0,
        le=1.0,
        validation_alias=AliasChoices(
            "MAX_LIQUIDITY_PARTICIPATION_RATE", "ORDER_LIQUIDITY_LIMIT_RATIO"
        ),
    )
    MAX_MONTHLY_LOSS: float = Field(
        default=-0.06,
        ge=-1.0,
        le=1.0,
        validation_alias=AliasChoices("MAX_MONTHLY_LOSS", "MONTHLY_LOSS_LIMIT"),
    )
    MAX_SINGLE_ORDER_VALUE_KRW: float = Field(
        default=2_000_000.0,
        ge=0.0,
        validation_alias=AliasChoices(
            "MAX_SINGLE_ORDER_VALUE_KRW", "MAX_ORDER_VALUE_PER_STOCK"
        ),
    )
    MAX_DAILY_TRADES: int = Field(
        default=30,
        ge=1,
        le=1000,
        validation_alias=AliasChoices("MAX_DAILY_TRADES", "MAX_DAILY_ORDER_COUNT"),
    )
    
    # Safety & Emergency Stop Settings
    KILL_SWITCH_ENABLED: bool = True
    EMERGENCY_STOP_ENABLED: bool = True
    LIVE_AUTO_ENABLED: bool = False
    RECONCILIATION_INTERVAL_SECONDS: int = Field(
        default=120,
        ge=10,
        le=3600,
        validation_alias=AliasChoices(
            "RECONCILIATION_INTERVAL_SECONDS", "RECONCILE_INTERVAL_SECONDS"
        ),
    )
    
    # Logging
    LOG_LEVEL: str = 'INFO'

    model_config = {
        "env_file": ".env",
        "env_file_encoding": "utf-8",
        "extra": "ignore",
        "case_sensitive": True,
        "populate_by_name": True,
    }

    @model_validator(mode='after')
    def validate_mode_and_env_matrix(self) -> 'Settings':
        """
        Validates the TRADING_MODE and KIS_ENV combination according to §5.3 matrix.
        Enforces fail-closed behavior for invalid combinations or missing secrets in live modes.
        """
        matrix = {
            'dry_run': [''],
            'paper_trading': [''],
            'kis_virtual': ['virtual'],
            'live_approval': ['real'],
            'live_auto': ['real'],
        }
        
        allowed_envs = matrix.get(self.TRADING_MODE, [])
        if self.KIS_ENV not in allowed_envs:
            raise ValueError(
                f"TRADING_MODE={self.TRADING_MODE} strictly requires KIS_ENV in {allowed_envs} but got '{self.KIS_ENV}'"
            )
            
        live_modes = {'live_approval', 'live_auto'}
        if self.TRADING_MODE in live_modes:
            required_keys = [
                'KIS_APP_KEY', 
                'KIS_APP_SECRET', 
                'KIS_ACCOUNT_NO', 
                'KIS_ACCOUNT_PASSWORD'
            ]
            missing = [k for k in required_keys if not getattr(self, k)]
            if missing:
                raise ValueError(f"{', '.join(missing)} is required")
                
        return self


# Singleton instance
settings = Settings()


def get_settings() -> Settings:
    """Helper function to retrieve the singleton settings instance."""
    return settings


def get_settings_for_mode(trading_mode: str) -> Settings:
    """Return a newly validated settings object for a requested runtime mode."""
    values = settings.model_dump()
    values["TRADING_MODE"] = trading_mode
    return Settings(_env_file=None, **values)
