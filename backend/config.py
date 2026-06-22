"""
Centralized configuration management for K-Stock Quant Auto-Trading system.
Loads environment variables, validates trading modes and KIS environment matrix,
and provides typed access to all configuration values.
"""

from typing import Literal
from decimal import Decimal
from pydantic import AliasChoices, Field, field_validator, model_validator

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
    KIS_PRODUCT_CODE: str = Field(default="01")
    KIS_HASHKEY_REQUIRED: bool = Field(default=True)
    KIS_REAL_READ_ONLY_ENABLED: bool = False
    KIS_REAL_ORDER_ENABLED: bool = False

    # Market-data credentials (read-only collectors; never serialized or logged)
    KRX_API_KEY: str | None = None
    DART_API_KEY: str | None = None

    # Operator Alerts
    TELEGRAM_ALERTS_ENABLED: bool = False
    TELEGRAM_BOT_TOKEN: str | None = None
    TELEGRAM_CHAT_ID: str | None = None
    TELEGRAM_ALERT_TIMEOUT_SECONDS: float = Field(default=10.0, gt=0.0, le=60.0)
    TELEGRAM_ALERT_MAX_RETRIES: int = Field(default=3, ge=1, le=10)
    TELEGRAM_ALERT_DEDUPE_WINDOW_SECONDS: int = Field(default=60, ge=0, le=3600)
    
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

    # AI Decision Validation
    MIN_AI_CONFIDENCE: float = Field(default=0.70, ge=0.0, le=1.0)
    MIN_AI_CONFIDENCE_BUY: float = Field(
        default=0.75,
        ge=0.0,
        le=1.0,
    )
    MIN_AI_CONFIDENCE_SELL: float = Field(
        default=0.70,
        ge=0.0,
        le=1.0,
    )
    MIN_AI_CONFIDENCE_HOLD: float = Field(
        default=0.50,
        ge=0.0,
        le=1.0,
    )
    MIN_AI_CONFIDENCE_REDUCE: float = Field(
        default=0.60,
        ge=0.0,
        le=1.0,
    )
    MIN_AI_CONFIDENCE_EXIT: float = Field(
        default=0.55,
        ge=0.0,
        le=1.0,
    )
    OPENROUTER_API_KEY: str | None = None
    OPENROUTER_MODEL: str = "qwen/qwen3.7-max"
    OPENROUTER_BASE_URL: str = "https://openrouter.ai/api/v1"
    AI_TIMEOUT_SECONDS: float = Field(default=20.0, gt=0.0, le=300.0)
    AI_MAX_RETRY: int = Field(default=2, ge=0, le=10)
    AI_RETRY_BACKOFF_SECONDS: float = Field(default=0.5, ge=0.0, le=60.0)
    AI_DECISION_TTL_SECONDS: int = Field(default=600, ge=1, le=3600)
    
    # Safety & Emergency Stop Settings
    KILL_SWITCH_ENABLED: bool = True
    EMERGENCY_STOP_ENABLED: bool = True
    SAFETY_CONTROL_TOKEN_SHA256: str | None = Field(
        default=None,
        pattern=r"^[0-9a-fA-F]{64}$",
    )
    LIVE_AUTO_ENABLED: bool = False
    LIVE_AUTO_RELEASE_MANIFEST_PATH: str = "state/live_auto_release_manifest.json"
    LIVE_AUTO_REQUIRE_RELEASE_MANIFEST: bool = True
    LIVE_AUTO_REQUIRE_RECONCILER_CLEAN: bool = True
    LIVE_AUTO_REQUIRE_NO_PENDING_APPROVALS: bool = True
    LIVE_AUTO_MAX_ORDER_VALUE_KRW: int = Field(default=1_000_000, ge=0)
    LIVE_AUTO_MAX_DAILY_NOTIONAL_KRW: int = Field(default=5_000_000, ge=0)
    LIVE_AUTO_MAX_DAILY_ORDER_COUNT: int = Field(default=5, ge=1, le=100)
    LIVE_AUTO_RECONCILIATION_MAX_AGE_SECONDS: int = Field(
        default=300,
        ge=10,
        le=3600,
    )
    RECONCILIATION_INTERVAL_SECONDS: int = Field(
        default=120,
        ge=10,
        le=3600,
        validation_alias=AliasChoices(
            "RECONCILIATION_INTERVAL_SECONDS", "RECONCILE_INTERVAL_SECONDS"
        ),
    )
    OPERATOR_APPROVAL_POLL_INTERVAL_SECONDS: float = Field(
        default=1.0,
        ge=0.1,
        le=60.0,
        validation_alias=AliasChoices(
            "OPERATOR_APPROVAL_POLL_INTERVAL_SECONDS",
            "OPERATOR_APPROVAL_POLL_INTERVAL",
        ),
    )
    OPERATOR_APPROVAL_MAX_WAIT_SECONDS: int = Field(
        default=300,
        ge=1,
        le=86400,
        validation_alias=AliasChoices(
            "OPERATOR_APPROVAL_MAX_WAIT_SECONDS",
            "OPERATOR_APPROVAL_MAX_WAIT",
        ),
    )
    OPERATOR_APPROVAL_DEFAULT_TTL_SECONDS: int = Field(
        default=300,
        ge=1,
        le=86400,
        validation_alias=AliasChoices(
            "OPERATOR_APPROVAL_DEFAULT_TTL_SECONDS",
            "OPERATOR_APPROVAL_DEFAULT_TTL",
        ),
    )
    
    # Logging
    LOG_LEVEL: str = 'INFO'

    # P2 Settings
    # Factor Weights (Must sum to 1.0)
    FACTOR_WEIGHT_VALUE: float = 0.20
    FACTOR_WEIGHT_MOMENTUM: float = 0.25
    FACTOR_WEIGHT_QUALITY: float = 0.20
    FACTOR_WEIGHT_LOW_VOLATILITY: float = 0.10
    FACTOR_WEIGHT_LIQUIDITY: float = 0.10
    FACTOR_WEIGHT_FUTURES_CONFIRMATION: float = 0.10
    FACTOR_WEIGHT_EVENT_RISK: float = 0.05

    # Minimum Completeness Check
    EOD_MIN_COMPLETENESS: float = 0.98

    # Quote Max Age Limits
    QUOTE_MAX_AGE_REGULAR_SECONDS: int = 5
    QUOTE_MAX_AGE_CLOSE_SECONDS: int = 60

    # Maximum Spread Limit (between 0.0 and 0.05)
    QUOTE_MAX_SPREAD_RATIO: float = 0.01

    # Collector Settings
    COLLECTOR_TIMEOUT_SECONDS: int = 10
    COLLECTOR_MAX_RETRIES: int = 3
    COLLECTOR_RATE_LIMIT_PER_SECOND: float = 5.0

    # Market Regime Thresholds and Multipliers
    REGIME_TREND_THRESHOLD: float = 0.0
    REGIME_BASIS_THRESHOLD: float = 0.0
    REGIME_VOLATILITY_THRESHOLD: float = 0.02
    REGIME_MULTIPLIER_RISK_ON: float = 1.0
    REGIME_MULTIPLIER_NEUTRAL: float = 0.8
    REGIME_MULTIPLIER_RISK_OFF: float = 0.3
    REGIME_MULTIPLIER_PANIC: float = 0.0

    # Manifest Max Age Settings
    DART_MANIFEST_MAX_AGE_MINUTES: int = 1440
    CORPORATE_ACTION_MANIFEST_MAX_AGE_MINUTES: int = 1440

    model_config = {
        "env_file": ".env",
        "env_file_encoding": "utf-8",
        "extra": "ignore",
        "case_sensitive": True,
        "populate_by_name": True,
    }

    @field_validator("SAFETY_CONTROL_TOKEN_SHA256", mode="before")
    @classmethod
    def normalize_empty_safety_control_hash(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @property
    def config_hash(self) -> str:
        """
        Computes a stable SHA-256 hash of all P2 settings using canonical unrounded Decimals.
        Excludes sensitive API credentials.
        """
        import json
        import hashlib
        p2_keys = [
            "FACTOR_WEIGHT_VALUE",
            "FACTOR_WEIGHT_MOMENTUM",
            "FACTOR_WEIGHT_QUALITY",
            "FACTOR_WEIGHT_LOW_VOLATILITY",
            "FACTOR_WEIGHT_LIQUIDITY",
            "FACTOR_WEIGHT_FUTURES_CONFIRMATION",
            "FACTOR_WEIGHT_EVENT_RISK",
            "EOD_MIN_COMPLETENESS",
            "QUOTE_MAX_AGE_REGULAR_SECONDS",
            "QUOTE_MAX_AGE_CLOSE_SECONDS",
            "QUOTE_MAX_SPREAD_RATIO",
            "COLLECTOR_TIMEOUT_SECONDS",
            "COLLECTOR_MAX_RETRIES",
            "COLLECTOR_RATE_LIMIT_PER_SECOND",
            "REGIME_TREND_THRESHOLD",
            "REGIME_BASIS_THRESHOLD",
            "REGIME_VOLATILITY_THRESHOLD",
            "REGIME_MULTIPLIER_RISK_ON",
            "REGIME_MULTIPLIER_NEUTRAL",
            "REGIME_MULTIPLIER_RISK_OFF",
            "REGIME_MULTIPLIER_PANIC",
            "DART_MANIFEST_MAX_AGE_MINUTES",
            "CORPORATE_ACTION_MANIFEST_MAX_AGE_MINUTES",
        ]
        canonical_dict = {}
        for key in sorted(p2_keys):
            val = getattr(self, key)
            if isinstance(val, (float, Decimal)):
                # str(Decimal(str(val))) preserves exact precision without floating point errors
                canonical_dict[key] = str(Decimal(str(val)))
            else:
                canonical_dict[key] = str(val)
        canonical_json = json.dumps(canonical_dict, sort_keys=True, ensure_ascii=True)
        return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()

    @model_validator(mode='after')
    def validate_mode_and_env_matrix(self) -> 'Settings':
        """
        Validates the TRADING_MODE and KIS_ENV combination according to §5.3 matrix.
        Enforces fail-closed behavior for invalid combinations or missing secrets in live modes.
        Enforces P2 validation constraints on weights, completeness, limits, and multipliers.
        """
        fields_set = set(self.model_fields_set)
        if "MIN_AI_CONFIDENCE" in fields_set:
            for field_name in (
                "MIN_AI_CONFIDENCE_BUY",
                "MIN_AI_CONFIDENCE_SELL",
                "MIN_AI_CONFIDENCE_HOLD",
                "MIN_AI_CONFIDENCE_REDUCE",
                "MIN_AI_CONFIDENCE_EXIT",
            ):
                if field_name not in fields_set:
                    setattr(self, field_name, self.MIN_AI_CONFIDENCE)

        # Validate matrix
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

        if self.KIS_REAL_ORDER_ENABLED:
            raise ValueError("KIS real order submission is unavailable in P3-11")
        if self.KIS_REAL_READ_ONLY_ENABLED and self.TRADING_MODE not in live_modes:
            raise ValueError(
                "KIS_REAL_READ_ONLY_ENABLED requires a live mode with KIS_ENV=real"
            )

        # P2 Weights Validation
        w_val = Decimal(str(self.FACTOR_WEIGHT_VALUE))
        w_mom = Decimal(str(self.FACTOR_WEIGHT_MOMENTUM))
        w_qlty = Decimal(str(self.FACTOR_WEIGHT_QUALITY))
        w_vol = Decimal(str(self.FACTOR_WEIGHT_LOW_VOLATILITY))
        w_liq = Decimal(str(self.FACTOR_WEIGHT_LIQUIDITY))
        w_fut = Decimal(str(self.FACTOR_WEIGHT_FUTURES_CONFIRMATION))
        w_evt = Decimal(str(self.FACTOR_WEIGHT_EVENT_RISK))

        # Check ranges
        for name, w in [
            ("FACTOR_WEIGHT_VALUE", w_val),
            ("FACTOR_WEIGHT_MOMENTUM", w_mom),
            ("FACTOR_WEIGHT_QUALITY", w_qlty),
            ("FACTOR_WEIGHT_LOW_VOLATILITY", w_vol),
            ("FACTOR_WEIGHT_LIQUIDITY", w_liq),
            ("FACTOR_WEIGHT_FUTURES_CONFIRMATION", w_fut),
            ("FACTOR_WEIGHT_EVENT_RISK", w_evt)
        ]:
            if not (Decimal("0.0") <= w <= Decimal("1.0")):
                raise ValueError(f"{name} must be between 0.0 and 1.0")

        total_weight = w_val + w_mom + w_qlty + w_vol + w_liq + w_fut + w_evt
        if abs(total_weight - Decimal("1.0")) > Decimal("1e-6"):
            raise ValueError(f"Factor weights must sum to 1.0 (got {total_weight})")

        # Positive and Safe Bounds Verification
        if self.EOD_MIN_COMPLETENESS <= 0.0 or self.EOD_MIN_COMPLETENESS > 1.0:
            raise ValueError("EOD_MIN_COMPLETENESS must be between 0.0 (exclusive) and 1.0")
        if self.QUOTE_MAX_AGE_REGULAR_SECONDS <= 0:
            raise ValueError("QUOTE_MAX_AGE_REGULAR_SECONDS must be strictly positive")
        if self.QUOTE_MAX_AGE_CLOSE_SECONDS <= 0:
            raise ValueError("QUOTE_MAX_AGE_CLOSE_SECONDS must be strictly positive")
        if not (0.0 < self.QUOTE_MAX_SPREAD_RATIO <= 0.05):
            raise ValueError("QUOTE_MAX_SPREAD_RATIO must be positive and not exceed 0.05")
        if self.COLLECTOR_TIMEOUT_SECONDS <= 0:
            raise ValueError("COLLECTOR_TIMEOUT_SECONDS must be strictly positive")
        if self.COLLECTOR_MAX_RETRIES < 0:
            raise ValueError("COLLECTOR_MAX_RETRIES must be non-negative")
        if self.COLLECTOR_RATE_LIMIT_PER_SECOND <= 0.0:
            raise ValueError("COLLECTOR_RATE_LIMIT_PER_SECOND must be strictly positive")
        if self.REGIME_VOLATILITY_THRESHOLD <= 0.0:
            raise ValueError("REGIME_VOLATILITY_THRESHOLD must be strictly positive")
        if self.DART_MANIFEST_MAX_AGE_MINUTES <= 0:
            raise ValueError("DART_MANIFEST_MAX_AGE_MINUTES must be strictly positive")
        if self.CORPORATE_ACTION_MANIFEST_MAX_AGE_MINUTES <= 0:
            raise ValueError("CORPORATE_ACTION_MANIFEST_MAX_AGE_MINUTES must be strictly positive")

        # Multipliers Checks
        m_on = self.REGIME_MULTIPLIER_RISK_ON
        m_neu = self.REGIME_MULTIPLIER_NEUTRAL
        m_off = self.REGIME_MULTIPLIER_RISK_OFF
        m_pan = self.REGIME_MULTIPLIER_PANIC

        for name, m in [
            ("REGIME_MULTIPLIER_RISK_ON", m_on),
            ("REGIME_MULTIPLIER_NEUTRAL", m_neu),
            ("REGIME_MULTIPLIER_RISK_OFF", m_off),
            ("REGIME_MULTIPLIER_PANIC", m_pan)
        ]:
            if not (0.0 <= m <= 1.0):
                raise ValueError(f"{name} must be between 0.0 and 1.0")

        if not (m_on >= m_neu >= m_off >= m_pan):
            raise ValueError(f"Regime multipliers order constraint violated: RISK_ON({m_on}) >= NEUTRAL({m_neu}) >= RISK_OFF({m_off}) >= PANIC({m_pan})")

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
