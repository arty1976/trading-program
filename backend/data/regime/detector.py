"""P3-T03 Deterministic market regime detector with lineage chain support.

Consumes market regime inputs and optional collector fixture data to classify
market regime (RISK_ON, NEUTRAL, RISK_OFF, CRISIS).
No network calls. All computations are deterministic given identical inputs.
Output includes lineage chain. Fail-closed on insufficient data.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any
from zoneinfo import ZoneInfo

from backend.data.collectors.base import NormalizedCollectorResult
from backend.data.factor_models import (
    FactorPolicy,
    FactorReasonCode,
    MarketRegime,
    MarketRegimeSnapshot,
)

KST = ZoneInfo("Asia/Seoul")
_QUANT = Decimal("0.000001")


class RegimeDetectionError(RuntimeError):
    """Raised when regime detection must fail closed."""


@dataclass(frozen=True)
class RegimeLineage:
    """Lineage chain for regime detection."""

    collector_hash: str
    regime_hash: str
    as_of_date: str


@dataclass(frozen=True)
class RegimeResult:
    """Result of regime detection."""

    regime: MarketRegime
    regime_score: Decimal
    reason_codes: list[FactorReasonCode]
    evidence: dict[str, Any]
    lineage: RegimeLineage
    snapshot: MarketRegimeSnapshot


class RegimeDetector:
    """Deterministic market regime detector.

    Classifies market regime based on:
    - Index trend (close vs MA20, MA60)
    - Market breadth (advancers vs decliners)
    - Market volatility relative to crisis threshold
    - Explicit crisis indicator

    No network calls. All computations are deterministic given identical
    inputs. Fail-closed on insufficient or invalid data for any field.
    """

    def __init__(self, policy: FactorPolicy | None = None) -> None:
        self.policy = policy or FactorPolicy()

    def detect(
        self,
        *,
        market_regime_inputs: dict[str, Any],
        as_of_date: date,
        now: datetime | None = None,
        collector_results: list[NormalizedCollectorResult] | None = None,
    ) -> RegimeResult:
        """Detect market regime from input data.

        Args:
            market_regime_inputs: Dict with required keys:
                - as_of_date: date matching the as_of_date parameter
                - index_close: index closing price (positive Decimal/str)
                - index_ma20: 20-day moving average (positive)
                - index_ma60: 60-day moving average (positive)
                - advancers: count of advancing stocks (non-negative int)
                - decliners: count of declining stocks (non-negative int)
                - market_volatility: volatility measure (non-negative)
                - crisis_indicator: bool (optional, default False)
            as_of_date: Target detection date.
            now: Optional timestamp for deterministic testing.
            collector_results: Optional collector results for lineage hash.

        Returns:
            RegimeResult with regime classification, evidence, and lineage.

        Raises:
            RegimeDetectionError: If inputs are insufficient or invalid.
        """
        created_at = (now or datetime.now(KST)).astimezone(KST)

        self._validate_inputs(market_regime_inputs, as_of_date)

        if collector_results:
            for result in collector_results:
                if result.network_calls > 0:
                    raise RegimeDetectionError(
                        f"Network calls detected in collector "
                        f"{result.collector_name}: {result.network_calls}"
                    )

        index_close = self._parse_decimal(
            market_regime_inputs["index_close"], "index_close"
        )
        index_ma20 = self._parse_decimal(
            market_regime_inputs["index_ma20"], "index_ma20"
        )
        index_ma60 = self._parse_decimal(
            market_regime_inputs["index_ma60"], "index_ma60"
        )
        advancers = self._parse_int(
            market_regime_inputs["advancers"], "advancers"
        )
        decliners = self._parse_int(
            market_regime_inputs["decliners"], "decliners"
        )
        volatility = self._parse_decimal(
            market_regime_inputs["market_volatility"], "market_volatility"
        )
        crisis_indicator = bool(
            market_regime_inputs.get("crisis_indicator", False)
        )

        if index_close <= 0:
            raise RegimeDetectionError("index_close must be positive")
        if index_ma20 <= 0:
            raise RegimeDetectionError("index_ma20 must be positive")
        if index_ma60 <= 0:
            raise RegimeDetectionError("index_ma60 must be positive")
        if advancers < 0:
            raise RegimeDetectionError("advancers cannot be negative")
        if decliners < 0:
            raise RegimeDetectionError("decliners cannot be negative")
        if volatility < 0:
            raise RegimeDetectionError("market_volatility cannot be negative")

        total_breadth = advancers + decliners
        if total_breadth <= 0:
            raise RegimeDetectionError(
                f"{FactorReasonCode.MARKET_REGIME_INPUT_MISSING.value}:"
                f"breadth (advancers + decliners must be > 0)"
            )

        trend_score = Decimal("0")
        trend_score += (
            Decimal("0.35") if index_close >= index_ma20 else Decimal("-0.35")
        )
        trend_score += (
            Decimal("0.35") if index_close >= index_ma60 else Decimal("-0.35")
        )

        breadth_ratio = Decimal(advancers) / Decimal(total_breadth)
        breadth_score = (breadth_ratio - Decimal("0.5")) * Decimal("0.6")

        volatility_penalty = min(
            volatility / Decimal("0.10"),
            Decimal("1"),
        ) * Decimal("0.4")

        regime_score = self._clamp_signed(
            trend_score + breadth_score - volatility_penalty
        )

        if (
            crisis_indicator
            or volatility >= self.policy.crisis_volatility_threshold
        ):
            regime = MarketRegime.CRISIS
            reason = FactorReasonCode.MARKET_REGIME_CRISIS
        elif regime_score >= Decimal("0.35"):
            regime = MarketRegime.RISK_ON
            reason = FactorReasonCode.MARKET_REGIME_RISK_ON
        elif regime_score <= Decimal("-0.35"):
            regime = MarketRegime.RISK_OFF
            reason = FactorReasonCode.MARKET_REGIME_RISK_OFF
        else:
            regime = MarketRegime.NEUTRAL
            reason = FactorReasonCode.MARKET_REGIME_NEUTRAL

        evidence: dict[str, Any] = {
            "index_close": index_close,
            "index_ma20": index_ma20,
            "index_ma60": index_ma60,
            "breadth_ratio": self._quantize(breadth_ratio),
            "market_volatility": volatility,
            "crisis_indicator": crisis_indicator,
            "trend_score": self._quantize(trend_score),
            "breadth_score": self._quantize(breadth_score),
            "volatility_penalty": self._quantize(volatility_penalty),
        }

        collector_hash = self._compute_collector_hash(collector_results)
        regime_hash = self._compute_regime_hash(
            as_of_date=as_of_date,
            regime=regime,
            regime_score=regime_score,
            evidence=evidence,
        )
        lineage = RegimeLineage(
            collector_hash=collector_hash,
            regime_hash=regime_hash,
            as_of_date=as_of_date.isoformat(),
        )

        snapshot = MarketRegimeSnapshot(
            as_of_date=as_of_date,
            created_at=created_at,
            regime=regime,
            regime_score=self._quantize(regime_score),
            reason_codes=[reason],
            evidence=evidence,
        )

        return RegimeResult(
            regime=regime,
            regime_score=self._quantize(regime_score),
            reason_codes=[reason],
            evidence=evidence,
            lineage=lineage,
            snapshot=snapshot,
        )

    def _validate_inputs(
        self,
        inputs: dict[str, Any],
        as_of_date: date,
    ) -> None:
        """Validate that all required inputs are present and not None."""
        required_fields = (
            "as_of_date",
            "index_close",
            "index_ma20",
            "index_ma60",
            "advancers",
            "decliners",
            "market_volatility",
        )
        missing = [
            field
            for field in required_fields
            if inputs.get(field) is None
        ]
        if missing:
            raise RegimeDetectionError(
                f"{FactorReasonCode.MARKET_REGIME_INPUT_MISSING.value}:"
                f"{','.join(missing)}"
            )

        input_date = self._parse_date(inputs["as_of_date"])
        if input_date != as_of_date:
            raise RegimeDetectionError(
                f"{FactorReasonCode.FACTOR_INPUT_STALE.value}:"
                f"market_regime as_of_date mismatch"
            )

    @staticmethod
    def _parse_date(value: Any) -> date:
        if value is None or value == "":
            raise RegimeDetectionError("Date value is None or empty")
        if isinstance(value, date) and not isinstance(value, datetime):
            return value
        if isinstance(value, datetime):
            return value.date()
        try:
            return date.fromisoformat(str(value))
        except (ValueError, TypeError) as exc:
            raise RegimeDetectionError(
                f"Invalid date value: {value}"
            ) from exc

    @staticmethod
    def _parse_decimal(value: Any, field_name: str) -> Decimal:
        if value is None or value == "":
            raise RegimeDetectionError(
                f"{FactorReasonCode.MARKET_REGIME_INPUT_MISSING.value}:"
                f"{field_name}"
            )
        try:
            return Decimal(str(value))
        except (InvalidOperation, ValueError) as exc:
            raise RegimeDetectionError(
                f"Invalid decimal value for {field_name}: {value}"
            ) from exc

    @staticmethod
    def _parse_int(value: Any, field_name: str) -> int:
        if value is None or value == "":
            raise RegimeDetectionError(
                f"{FactorReasonCode.MARKET_REGIME_INPUT_MISSING.value}:"
                f"{field_name}"
            )
        try:
            return int(value)
        except (TypeError, ValueError) as exc:
            raise RegimeDetectionError(
                f"Invalid integer value for {field_name}: {value}"
            ) from exc

    @staticmethod
    def _clamp_signed(value: Decimal) -> Decimal:
        return max(Decimal("-1"), min(Decimal("1"), value))

    @staticmethod
    def _quantize(value: Decimal) -> Decimal:
        return value.quantize(_QUANT, rounding=ROUND_HALF_UP)

    @staticmethod
    def _compute_collector_hash(
        collector_results: list[NormalizedCollectorResult] | None,
    ) -> str:
        """Compute deterministic hash from collector output fingerprints."""
        if not collector_results:
            return hashlib.sha256(b"no_collectors").hexdigest()
        payload = {
            result.collector_name.value: result.output_fingerprint
            for result in collector_results
        }
        canonical = json.dumps(
            payload,
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @staticmethod
    def _compute_regime_hash(
        *,
        as_of_date: date,
        regime: MarketRegime,
        regime_score: Decimal,
        evidence: dict[str, Any],
    ) -> str:
        """Compute deterministic hash from regime detection outputs."""
        payload = {
            "as_of_date": as_of_date.isoformat(),
            "regime": regime.value,
            "regime_score": str(regime_score),
            "evidence": {
                k: str(v) if isinstance(v, Decimal) else v
                for k, v in sorted(evidence.items())
            },
        }
        canonical = json.dumps(
            payload,
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
