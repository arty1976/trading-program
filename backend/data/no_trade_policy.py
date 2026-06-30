"""NO_TRADE-on-missing-data policy for the data layer.

Enforces fail-closed behavior when required data is missing.
Never substitutes random or default values for missing data.
Returns a NoTradeSignal when data is missing, allowing callers to
produce NO_TRADE signals downstream.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.logging_utils import get_logger

logger = get_logger(__name__)


class NoTradeSignal(BaseModel):
    """Result of NO_TRADE policy evaluation.

    When signal is 'NO_TRADE', the caller must not proceed with trading.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    signal: Literal["NO_TRADE"] = "NO_TRADE"
    symbol: str = Field(min_length=1, max_length=20)
    reason: str = Field(min_length=1, max_length=500)
    missing_fields: list[str] = Field(default_factory=list)

    @field_validator("missing_fields")
    @classmethod
    def normalize_missing_fields(cls, value: list[str]) -> list[str]:
        return sorted({item.strip() for item in value if item.strip()})


class MissingDataPolicy:
    """Enforces NO_TRADE-on-missing-data policy.

    When required data fields are missing, returns a NoTradeSignal.
    Never substitutes random or default values.
    Returns None when all required data is present.
    """

    REQUIRED_OHLCV_FIELDS: tuple[str, ...] = (
        "open_price",
        "high_price",
        "low_price",
        "close_price",
        "volume",
    )

    REQUIRED_FACTOR_FIELDS: tuple[str, ...] = (
        "market_cap",
        "foreign_net_buy",
        "institution_net_buy",
    )

    REQUIRED_REGIME_FIELDS: tuple[str, ...] = (
        "index_close",
        "index_ma20",
        "index_ma60",
        "advancers",
        "decliners",
        "market_volatility",
    )

    REQUIRED_PRICE_HISTORY_FIELDS: tuple[str, ...] = (
        "close_price",
        "volume",
        "trading_value",
    )

    @staticmethod
    def check_ohlcv(
        *,
        symbol: str,
        record: dict[str, Any] | None,
    ) -> NoTradeSignal | None:
        """Check OHLCV record for missing fields.

        Returns NoTradeSignal if any required field is missing or None.
        Returns None if all required fields are present.
        """
        if record is None:
            logger.warning("NO_TRADE: OHLCV record is None for %s", symbol)
            return NoTradeSignal(
                symbol=symbol,
                reason="OHLCV record is None",
                missing_fields=["record"],
            )

        missing = [
            field
            for field in MissingDataPolicy.REQUIRED_OHLCV_FIELDS
            if field not in record or _is_missing(record[field])
        ]
        if missing:
            logger.warning(
                "NO_TRADE: Missing OHLCV fields for %s: %s",
                symbol,
                missing,
            )
            return NoTradeSignal(
                symbol=symbol,
                reason=f"Missing required OHLCV fields: {missing}",
                missing_fields=missing,
            )
        return None

    @staticmethod
    def check_factor_inputs(
        *,
        symbol: str,
        record: dict[str, Any] | None,
    ) -> NoTradeSignal | None:
        """Check factor input record for missing fields.

        Returns NoTradeSignal if any required field is missing or None.
        Returns None if all required fields are present.
        """
        if record is None:
            logger.warning("NO_TRADE: Factor input record is None for %s", symbol)
            return NoTradeSignal(
                symbol=symbol,
                reason="Factor input record is None",
                missing_fields=["record"],
            )

        missing = [
            field
            for field in MissingDataPolicy.REQUIRED_FACTOR_FIELDS
            if field not in record or _is_missing(record[field])
        ]
        if missing:
            logger.warning(
                "NO_TRADE: Missing factor fields for %s: %s",
                symbol,
                missing,
            )
            return NoTradeSignal(
                symbol=symbol,
                reason=f"Missing required factor fields: {missing}",
                missing_fields=missing,
            )
        return None

    @staticmethod
    def check_regime_inputs(
        *,
        record: dict[str, Any] | None,
    ) -> NoTradeSignal | None:
        """Check market regime inputs for missing fields.

        Returns NoTradeSignal if any required field is missing or None.
        Returns None if all required fields are present.
        """
        if record is None:
            logger.warning("NO_TRADE: Market regime record is None")
            return NoTradeSignal(
                symbol="MARKET",
                reason="Market regime record is None",
                missing_fields=["record"],
            )

        missing = [
            field
            for field in MissingDataPolicy.REQUIRED_REGIME_FIELDS
            if field not in record or _is_missing(record[field])
        ]
        if missing:
            logger.warning("NO_TRADE: Missing regime fields: %s", missing)
            return NoTradeSignal(
                symbol="MARKET",
                reason=f"Missing required regime fields: {missing}",
                missing_fields=missing,
            )
        return None

    @staticmethod
    def check_price_history(
        *,
        symbol: str,
        records: list[dict[str, Any]] | None,
        min_records: int = 2,
    ) -> NoTradeSignal | None:
        """Check price history for missing or insufficient data.

        Returns NoTradeSignal if records are missing, insufficient, or
        any record is missing required fields.
        Returns None if all records are complete.
        """
        if records is None:
            logger.warning("NO_TRADE: Price history is None for %s", symbol)
            return NoTradeSignal(
                symbol=symbol,
                reason="Price history is None",
                missing_fields=["price_history"],
            )

        if len(records) < min_records:
            logger.warning(
                "NO_TRADE: Price history has %d records, minimum %d required for %s",
                len(records),
                min_records,
                symbol,
            )
            return NoTradeSignal(
                symbol=symbol,
                reason=(
                    f"Price history has {len(records)} records, "
                    f"minimum {min_records} required"
                ),
                missing_fields=["price_history"],
            )

        for i, record in enumerate(records):
            missing = [
                field
                for field in MissingDataPolicy.REQUIRED_PRICE_HISTORY_FIELDS
                if field not in record or _is_missing(record[field])
            ]
            if missing:
                logger.warning(
                    "NO_TRADE: Price history record %d missing fields for %s: %s",
                    i,
                    symbol,
                    missing,
                )
                return NoTradeSignal(
                    symbol=symbol,
                    reason=f"Price history record {i} missing fields: {missing}",
                    missing_fields=[f"record[{i}].{m}" for m in missing],
                )
        return None

    @staticmethod
    def check_all(
        *,
        symbol: str,
        ohlcv_record: dict[str, Any] | None,
        factor_record: dict[str, Any] | None,
        regime_record: dict[str, Any] | None,
        price_history: list[dict[str, Any]] | None,
        min_history: int = 2,
    ) -> NoTradeSignal | None:
        """Check all data sources for missing fields.

        Returns the first NoTradeSignal found, or None if all data is complete.
        """
        checks = [
            MissingDataPolicy.check_ohlcv(symbol=symbol, record=ohlcv_record),
            MissingDataPolicy.check_factor_inputs(symbol=symbol, record=factor_record),
            MissingDataPolicy.check_regime_inputs(record=regime_record),
            MissingDataPolicy.check_price_history(
                symbol=symbol,
                records=price_history,
                min_records=min_history,
            ),
        ]
        for result in checks:
            if result is not None:
                return result
        return None


def _is_missing(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())
