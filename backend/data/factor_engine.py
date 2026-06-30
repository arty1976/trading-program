"""Fixture-first P5C factor engine and market-regime calculator."""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from statistics import pstdev
from typing import Any
from zoneinfo import ZoneInfo

from backend.data.collectors.base import (
    SUPPORTED_SCHEMA_VERSION,
    CollectorName,
    CollectorStatus,
    NormalizedCollectorResult,
)
from backend.data.factor_models import (
    FACTOR_SCHEMA_VERSION,
    CandidateFactorEvidence,
    FactorBuildManifest,
    FactorName,
    FactorPolicy,
    FactorQualityStatus,
    FactorReasonCode,
    FactorScore,
    FactorSnapshot,
    MarketRegime,
    MarketRegimeSnapshot,
)
from backend.data.universe_contracts import (
    UniverseUnusableError,
    assert_universe_usable_for_factor_engine,
)
from backend.data.universe_models import UniverseSnapshot
from backend.deterministic_ids import deterministic_evidence_id


KST = ZoneInfo("Asia/Seoul")
_QUANT = Decimal("0.000001")


class FactorInputError(RuntimeError):
    """Raised when P5C inputs must fail closed before factor calculation."""


class FactorEngine:
    def __init__(self, policy: FactorPolicy | None = None) -> None:
        self.policy = policy or FactorPolicy()

    def build(
        self,
        *,
        universe: UniverseSnapshot,
        daily_prices: NormalizedCollectorResult,
        financials: NormalizedCollectorResult,
        price_history: list[dict[str, Any]],
        factor_inputs: list[dict[str, Any]],
        market_regime_inputs: dict[str, Any],
        as_of_date: date,
        now: datetime | None = None,
        trading_mode: str = "dry_run",
    ) -> FactorSnapshot:
        created_at = (now or datetime.now(KST)).astimezone(KST)
        self._assert_universe(universe, trading_mode=trading_mode)
        self._validate_collector(
            daily_prices,
            expected=CollectorName.KRX_DAILY,
            label="daily_prices",
        )
        self._validate_collector(
            financials,
            expected=CollectorName.DART_FINANCIALS,
            label="financials",
        )

        included_symbols = universe.included_symbols
        daily_map = _index_records(daily_prices.records, label="daily_prices")
        financial_map = _index_records(financials.records, label="financials")
        history_map = _group_price_history(price_history)
        input_map = _index_factor_inputs(factor_inputs)

        self._validate_symbol_inputs(
            symbols=included_symbols,
            daily_map=daily_map,
            financial_map=financial_map,
            history_map=history_map,
            input_map=input_map,
            as_of_date=as_of_date,
        )

        market_regime = self._market_regime(
            market_regime_inputs,
            as_of_date=as_of_date,
            created_at=created_at,
        )
        scores: list[FactorScore] = []
        for symbol in included_symbols:
            history = sorted(
                history_map[symbol],
                key=lambda row: _as_date(row.get("trade_date"), field="trade_date"),
            )
            scores.extend(
                self._symbol_scores(
                    symbol=symbol,
                    daily=daily_map[symbol],
                    financial=financial_map[symbol],
                    history=history,
                    factor_input=input_map[symbol],
                )
            )

        snapshot_id = deterministic_evidence_id(
            "FAC",
            as_of_date,
            {
                "universe": universe.output_fingerprint,
                "daily_prices": daily_prices.output_fingerprint,
                "financials": financials.output_fingerprint,
                "price_history": price_history,
                "factor_inputs": factor_inputs,
                "market_regime_inputs": market_regime_inputs,
                "policy": self.policy.model_dump(mode="json"),
            },
        )
        candidates = _candidate_evidence(
            scores=scores,
            snapshot_id=snapshot_id,
            universe_snapshot_id=universe.snapshot_id,
            market_regime=market_regime.regime,
        )
        output_fingerprint = _output_fingerprint(
            as_of_date=as_of_date,
            universe_snapshot_id=universe.snapshot_id,
            universe_output_fingerprint=universe.output_fingerprint,
            market_regime=market_regime,
            scores=scores,
            candidates=candidates,
            policy=self.policy,
        )
        reason_counts = Counter(
            code.value
            for score in scores
            for code in score.reason_codes
        )
        reason_counts.update(code.value for code in market_regime.reason_codes)
        manifest = FactorBuildManifest(
            snapshot_id=snapshot_id,
            as_of_date=as_of_date,
            created_at=created_at,
            status=FactorQualityStatus.PASS,
            universe_snapshot_id=universe.snapshot_id,
            universe_output_fingerprint=universe.output_fingerprint,
            input_fingerprints={
                "universe": universe.output_fingerprint,
                "daily_prices": daily_prices.output_fingerprint,
                "financials": financials.output_fingerprint,
                "price_history": _fingerprint_payload(price_history),
                "factor_inputs": _fingerprint_payload(factor_inputs),
                "market_regime_inputs": _fingerprint_payload(market_regime_inputs),
            },
            output_fingerprint=output_fingerprint,
            symbol_count=len(included_symbols),
            factor_score_count=len(scores),
            candidate_count=len(candidates),
            market_regime=market_regime.regime,
            reason_counts=dict(sorted(reason_counts.items())),
            policy=self.policy.model_dump(mode="json"),
            network_calls=(
                universe.manifest.network_calls
                + daily_prices.network_calls
                + financials.network_calls
            ),
        )
        return FactorSnapshot(
            snapshot_id=snapshot_id,
            as_of_date=as_of_date,
            created_at=created_at,
            universe_snapshot_id=universe.snapshot_id,
            universe_output_fingerprint=universe.output_fingerprint,
            quality_status=FactorQualityStatus.PASS,
            scores=sorted(scores, key=lambda score: (score.symbol, score.factor.value)),
            market_regime=market_regime,
            candidates=candidates,
            output_fingerprint=output_fingerprint,
            manifest=manifest,
        )

    @staticmethod
    def _assert_universe(
        universe: UniverseSnapshot,
        *,
        trading_mode: str,
    ) -> None:
        try:
            assert_universe_usable_for_factor_engine(
                universe,
                trading_mode=trading_mode,
            )
        except UniverseUnusableError as exc:
            raise FactorInputError(
                f"{FactorReasonCode.UNIVERSE_NOT_PASS.value}:{exc}"
            ) from exc

    def _validate_collector(
        self,
        result: NormalizedCollectorResult,
        *,
        expected: CollectorName,
        label: str,
    ) -> None:
        errors: list[str] = []
        if result.collector_name is not expected:
            errors.append(f"COLLECTOR_NAME_MISMATCH:{label}")
        if result.status is not CollectorStatus.PASS:
            errors.append(f"COLLECTOR_STATUS_NOT_PASS:{label}")
        if result.is_stale:
            errors.append(f"COLLECTOR_STALE:{label}")
        if result.schema_version != SUPPORTED_SCHEMA_VERSION:
            errors.append(f"COLLECTOR_SCHEMA_UNSUPPORTED:{label}")
        if result.errors:
            errors.append(f"COLLECTOR_ERRORS_PRESENT:{label}")
        if not result.records:
            errors.append(f"COLLECTOR_EMPTY:{label}")
        if result.network_calls > 0 and not self.policy.allow_network_calls:
            errors.append(f"{FactorReasonCode.FACTOR_INPUT_NETWORK_FORBIDDEN.value}:{label}")
        if errors:
            raise FactorInputError(";".join(errors))

    def _validate_symbol_inputs(
        self,
        *,
        symbols: list[str],
        daily_map: dict[str, dict[str, Any]],
        financial_map: dict[str, dict[str, Any]],
        history_map: dict[str, list[dict[str, Any]]],
        input_map: dict[str, dict[str, Any]],
        as_of_date: date,
    ) -> None:
        errors: list[str] = []
        for symbol in symbols:
            daily = daily_map.get(symbol)
            if daily is None:
                errors.append(f"{FactorReasonCode.FACTOR_INPUT_MISSING.value}:{symbol}:daily")
            else:
                errors.extend(_daily_errors(symbol, daily, as_of_date))

            financial = financial_map.get(symbol)
            if financial is None:
                errors.append(
                    f"{FactorReasonCode.FINANCIAL_FIELD_MISSING.value}:{symbol}:financial"
                )
            else:
                errors.extend(_financial_errors(symbol, financial))

            history = history_map.get(symbol)
            if not history:
                errors.append(f"{FactorReasonCode.PRICE_HISTORY_MISSING.value}:{symbol}")
            else:
                errors.extend(
                    _history_errors(
                        symbol,
                        history,
                        as_of_date=as_of_date,
                        minimum_points=self.policy.minimum_history_points,
                    )
                )

            factor_input = input_map.get(symbol)
            if factor_input is None:
                errors.append(
                    f"{FactorReasonCode.FACTOR_INPUT_MISSING.value}:{symbol}:factor_inputs"
                )
            else:
                errors.extend(_factor_input_errors(symbol, factor_input, as_of_date))
        if errors:
            raise FactorInputError(";".join(sorted(set(errors))))

    def _symbol_scores(
        self,
        *,
        symbol: str,
        daily: dict[str, Any],
        financial: dict[str, Any],
        history: list[dict[str, Any]],
        factor_input: dict[str, Any],
    ) -> list[FactorScore]:
        close = _decimal(daily["close_price"], symbol=symbol, field="close_price")
        trading_value = _decimal(
            daily["trading_value"],
            symbol=symbol,
            field="trading_value",
        )
        market_cap = _decimal(
            factor_input["market_cap"],
            symbol=symbol,
            field="market_cap",
        )
        revenue = _decimal(financial["revenue"], symbol=symbol, field="revenue")
        operating_income = _decimal(
            financial["operating_income"],
            symbol=symbol,
            field="operating_income",
        )
        net_income = _decimal(
            financial["net_income"],
            symbol=symbol,
            field="net_income",
        )
        equity = _decimal(financial["equity"], symbol=symbol, field="equity")
        assets = _decimal(financial["assets"], symbol=symbol, field="assets")
        liabilities = _decimal(
            financial["liabilities"],
            symbol=symbol,
            field="liabilities",
        )
        history_closes = [
            _decimal(row["close_price"], symbol=symbol, field="history.close_price")
            for row in history
        ]
        history_values = [
            _decimal(row["trading_value"], symbol=symbol, field="history.trading_value")
            for row in history
        ]
        history_volumes = [
            _int(row["volume"], symbol=symbol, field="history.volume")
            for row in history
        ]

        earnings_yield = net_income / market_cap
        book_to_market = equity / market_cap
        value_score = _average(
            _clamp((earnings_yield + Decimal("0.05")) / Decimal("0.15")),
            _clamp(book_to_market / Decimal("1.0")),
        )

        momentum_return = (history_closes[-1] / history_closes[0]) - Decimal("1")
        momentum_score = _clamp((momentum_return + Decimal("0.20")) / Decimal("0.40"))

        roe = net_income / equity
        operating_margin = operating_income / revenue
        debt_ratio = liabilities / assets
        quality_score = _average(
            _clamp(roe / Decimal("0.20")),
            _clamp(operating_margin / Decimal("0.20")),
            _clamp(Decimal("1") - debt_ratio),
        )

        returns = [
            float((history_closes[index] / history_closes[index - 1]) - Decimal("1"))
            for index in range(1, len(history_closes))
        ]
        volatility = Decimal(str(pstdev(returns))) if returns else Decimal("0")
        low_volatility_score = _clamp(
            Decimal("1") - volatility / self.policy.favorable_volatility_threshold
        )

        average_trading_value = _average(*history_values)
        average_volume = Decimal(sum(history_volumes)) / Decimal(len(history_volumes))
        liquidity_score = _clamp(
            average_trading_value / (self.policy.minimum_average_trading_value * 3)
        )

        foreign_net_buy = _decimal(
            factor_input["foreign_net_buy"],
            symbol=symbol,
            field="foreign_net_buy",
        )
        institution_net_buy = _decimal(
            factor_input["institution_net_buy"],
            symbol=symbol,
            field="institution_net_buy",
        )
        flow_ratio = (foreign_net_buy + institution_net_buy) / trading_value
        flow_score = _clamp((flow_ratio + Decimal("0.02")) / Decimal("0.04"))

        return [
            FactorScore(
                symbol=symbol,
                factor=FactorName.VALUE,
                score=_q(value_score),
                reason_codes=[_value_reason(value_score)],
                evidence={
                    "earnings_yield": _q(earnings_yield),
                    "book_to_market": _q(book_to_market),
                    "market_cap": market_cap,
                },
            ),
            FactorScore(
                symbol=symbol,
                factor=FactorName.MOMENTUM,
                score=_q(momentum_score),
                reason_codes=[_momentum_reason(momentum_return)],
                evidence={
                    "start_close": history_closes[0],
                    "end_close": close,
                    "period_return": _q(momentum_return),
                },
            ),
            FactorScore(
                symbol=symbol,
                factor=FactorName.QUALITY,
                score=_q(quality_score),
                reason_codes=[_quality_reason(quality_score)],
                evidence={
                    "roe": _q(roe),
                    "operating_margin": _q(operating_margin),
                    "debt_ratio": _q(debt_ratio),
                },
            ),
            FactorScore(
                symbol=symbol,
                factor=FactorName.LOW_VOLATILITY,
                score=_q(low_volatility_score),
                reason_codes=[_volatility_reason(volatility, self.policy)],
                evidence={"daily_return_volatility": _q(volatility)},
            ),
            FactorScore(
                symbol=symbol,
                factor=FactorName.LIQUIDITY,
                score=_q(liquidity_score),
                reason_codes=[_liquidity_reason(average_trading_value, self.policy)],
                evidence={
                    "average_trading_value": _q(average_trading_value),
                    "average_volume": _q(average_volume),
                },
            ),
            FactorScore(
                symbol=symbol,
                factor=FactorName.TRADING_VALUE_FLOW,
                score=_q(flow_score),
                reason_codes=[_flow_reason(flow_ratio)],
                evidence={
                    "foreign_net_buy": foreign_net_buy,
                    "institution_net_buy": institution_net_buy,
                    "flow_ratio": _q(flow_ratio),
                },
            ),
        ]

    def _market_regime(
        self,
        market_regime_inputs: dict[str, Any],
        *,
        as_of_date: date,
        created_at: datetime,
    ) -> MarketRegimeSnapshot:
        missing = [
            field_name
            for field_name in (
                "as_of_date",
                "index_close",
                "index_ma20",
                "index_ma60",
                "advancers",
                "decliners",
                "market_volatility",
            )
            if market_regime_inputs.get(field_name) is None
        ]
        if missing:
            raise FactorInputError(
                f"{FactorReasonCode.MARKET_REGIME_INPUT_MISSING.value}:{','.join(missing)}"
            )
        input_date = _as_date(
            market_regime_inputs["as_of_date"],
            field="market_regime.as_of_date",
        )
        if input_date != as_of_date:
            raise FactorInputError(
                f"{FactorReasonCode.FACTOR_INPUT_STALE.value}:market_regime"
            )

        index_close = _decimal(
            market_regime_inputs["index_close"],
            symbol="MARKET",
            field="index_close",
        )
        index_ma20 = _decimal(
            market_regime_inputs["index_ma20"],
            symbol="MARKET",
            field="index_ma20",
        )
        index_ma60 = _decimal(
            market_regime_inputs["index_ma60"],
            symbol="MARKET",
            field="index_ma60",
        )
        advancers = _int(
            market_regime_inputs["advancers"],
            symbol="MARKET",
            field="advancers",
        )
        decliners = _int(
            market_regime_inputs["decliners"],
            symbol="MARKET",
            field="decliners",
        )
        volatility = _decimal(
            market_regime_inputs["market_volatility"],
            symbol="MARKET",
            field="market_volatility",
        )
        crisis_indicator = bool(market_regime_inputs.get("crisis_indicator", False))

        total_breadth = advancers + decliners
        if total_breadth <= 0:
            raise FactorInputError(
                f"{FactorReasonCode.MARKET_REGIME_INPUT_MISSING.value}:breadth"
            )
        trend_score = Decimal("0")
        trend_score += Decimal("0.35") if index_close >= index_ma20 else Decimal("-0.35")
        trend_score += Decimal("0.35") if index_close >= index_ma60 else Decimal("-0.35")
        breadth_ratio = Decimal(advancers) / Decimal(total_breadth)
        breadth_score = (breadth_ratio - Decimal("0.5")) * Decimal("0.6")
        volatility_penalty = min(volatility / Decimal("0.10"), Decimal("1")) * Decimal("0.4")
        regime_score = _clamp_signed(trend_score + breadth_score - volatility_penalty)

        if crisis_indicator or volatility >= self.policy.crisis_volatility_threshold:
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

        return MarketRegimeSnapshot(
            as_of_date=as_of_date,
            created_at=created_at,
            regime=regime,
            regime_score=_q(regime_score),
            reason_codes=[reason],
            evidence={
                "index_close": index_close,
                "index_ma20": index_ma20,
                "index_ma60": index_ma60,
                "breadth_ratio": _q(breadth_ratio),
                "market_volatility": volatility,
                "crisis_indicator": crisis_indicator,
            },
        )


def _daily_errors(symbol: str, row: dict[str, Any], as_of_date: date) -> list[str]:
    errors: list[str] = []
    try:
        if _as_date(row.get("trade_date"), field="trade_date") != as_of_date:
            errors.append(f"{FactorReasonCode.FACTOR_INPUT_STALE.value}:{symbol}:daily")
        for field_name in ("open_price", "high_price", "low_price", "close_price"):
            _decimal(row.get(field_name), symbol=symbol, field=field_name)
        _int(row.get("volume"), symbol=symbol, field="volume")
        _decimal(row.get("trading_value"), symbol=symbol, field="trading_value")
    except FactorInputError as exc:
        errors.append(str(exc))
    if row.get("quality_status", "PASS") != "PASS":
        errors.append(f"{FactorReasonCode.FACTOR_INPUT_STALE.value}:{symbol}:daily")
    return errors


def _financial_errors(symbol: str, row: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    for field_name in (
        "revenue",
        "operating_income",
        "net_income",
        "equity",
        "assets",
        "liabilities",
    ):
        try:
            _decimal(row.get(field_name), symbol=symbol, field=field_name)
        except FactorInputError as exc:
            errors.append(str(exc))
    return errors


def _history_errors(
    symbol: str,
    rows: list[dict[str, Any]],
    *,
    as_of_date: date,
    minimum_points: int,
) -> list[str]:
    errors: list[str] = []
    if len(rows) < minimum_points:
        errors.append(f"{FactorReasonCode.PRICE_HISTORY_TOO_SHORT.value}:{symbol}")
    try:
        dates = sorted(_as_date(row.get("trade_date"), field="trade_date") for row in rows)
        if dates[-1] != as_of_date:
            errors.append(f"{FactorReasonCode.PRICE_HISTORY_STALE.value}:{symbol}")
        for row in rows:
            _decimal(row.get("close_price"), symbol=symbol, field="history.close_price")
            _int(row.get("volume"), symbol=symbol, field="history.volume")
            _decimal(
                row.get("trading_value"),
                symbol=symbol,
                field="history.trading_value",
            )
    except FactorInputError as exc:
        errors.append(str(exc))
    return errors


def _factor_input_errors(
    symbol: str,
    row: dict[str, Any],
    as_of_date: date,
) -> list[str]:
    errors: list[str] = []
    try:
        input_date = _as_date(row.get("as_of_date"), field="as_of_date")
        if input_date != as_of_date:
            errors.append(f"{FactorReasonCode.FACTOR_INPUT_STALE.value}:{symbol}:factor_inputs")
        for field_name in ("market_cap", "foreign_net_buy", "institution_net_buy"):
            _decimal(row.get(field_name), symbol=symbol, field=field_name)
    except FactorInputError as exc:
        errors.append(str(exc))
    return errors


def _index_records(
    records: list[dict[str, Any]],
    *,
    label: str,
) -> dict[str, dict[str, Any]]:
    indexed: dict[str, dict[str, Any]] = {}
    duplicates: set[str] = set()
    for record in records:
        symbol = str(record.get("symbol", ""))
        if not symbol:
            continue
        if symbol in indexed:
            duplicates.add(symbol)
        else:
            indexed[symbol] = record
    if duplicates:
        raise FactorInputError(f"DUPLICATE_SYMBOL_DATA:{label}:{','.join(sorted(duplicates))}")
    return indexed


def _group_price_history(records: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        symbol = str(record.get("symbol", ""))
        if symbol:
            grouped[symbol].append(record)
    return grouped


def _index_factor_inputs(records: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return _index_records(records, label="factor_inputs")


def _candidate_evidence(
    *,
    scores: list[FactorScore],
    snapshot_id: str,
    universe_snapshot_id: str,
    market_regime: MarketRegime,
) -> list[CandidateFactorEvidence]:
    by_symbol: dict[str, list[FactorScore]] = defaultdict(list)
    for score in scores:
        by_symbol[score.symbol].append(score)

    rows: list[tuple[str, Decimal, dict[FactorName, Decimal], list[FactorReasonCode]]] = []
    for symbol, symbol_scores in by_symbol.items():
        factor_scores = {score.factor: score.score for score in symbol_scores}
        composite = _average(*factor_scores.values())
        reason_codes = sorted(
            {code for score in symbol_scores for code in score.reason_codes},
            key=lambda item: item.value,
        )
        rows.append((symbol, composite, factor_scores, reason_codes))

    ranked = sorted(rows, key=lambda item: (-item[1], item[0]))
    return [
        CandidateFactorEvidence(
            symbol=symbol,
            rank=index + 1,
            composite_score=_q(composite),
            factor_scores={factor: _q(score) for factor, score in factor_scores.items()},
            reason_codes=reason_codes,
            evidence={
                "factor_snapshot_id": snapshot_id,
                "candidate_contract": FACTOR_SCHEMA_VERSION,
            },
            universe_snapshot_id=universe_snapshot_id,
            factor_snapshot_id=snapshot_id,
            market_regime=market_regime,
        )
        for index, (symbol, composite, factor_scores, reason_codes) in enumerate(ranked)
    ]


def _as_date(value: Any, *, field: str) -> date:
    if value is None or value == "":
        raise FactorInputError(f"{FactorReasonCode.FACTOR_INPUT_MISSING.value}:{field}")
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise FactorInputError(f"{FactorReasonCode.FACTOR_INPUT_STALE.value}:{field}") from exc


def _decimal(value: Any, *, symbol: str, field: str) -> Decimal:
    if value is None or value == "":
        raise FactorInputError(
            f"{_field_reason(field).value}:{symbol}:{field}"
        )
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise FactorInputError(
            f"{_field_reason(field).value}:{symbol}:{field}"
        ) from exc
    if parsed < 0 and not _allows_negative(field):
        raise FactorInputError(f"{_field_reason(field).value}:{symbol}:{field}")
    if _requires_positive(field) and parsed <= 0:
        raise FactorInputError(f"{_field_reason(field).value}:{symbol}:{field}")
    return parsed


def _int(value: Any, *, symbol: str, field: str) -> int:
    if value is None or value == "":
        raise FactorInputError(
            f"{FactorReasonCode.VOLUME_FIELD_INVALID.value}:{symbol}:{field}"
        )
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise FactorInputError(
            f"{FactorReasonCode.VOLUME_FIELD_INVALID.value}:{symbol}:{field}"
        ) from exc
    if parsed < 0:
        raise FactorInputError(
            f"{FactorReasonCode.VOLUME_FIELD_INVALID.value}:{symbol}:{field}"
        )
    if "volume" in field and parsed <= 0:
        raise FactorInputError(
            f"{FactorReasonCode.VOLUME_FIELD_INVALID.value}:{symbol}:{field}"
        )
    return parsed


def _field_reason(field: str) -> FactorReasonCode:
    if "volume" in field and "trading_value" not in field:
        return FactorReasonCode.VOLUME_FIELD_INVALID
    if "trading_value" in field:
        return FactorReasonCode.TRADING_VALUE_FIELD_INVALID
    if field in {
        "revenue",
        "operating_income",
        "net_income",
        "equity",
        "assets",
        "liabilities",
    }:
        return FactorReasonCode.FINANCIAL_FIELD_MISSING
    if field in {"market_cap", "foreign_net_buy", "institution_net_buy"}:
        return FactorReasonCode.FACTOR_INPUT_MISSING
    return FactorReasonCode.PRICE_FIELD_INVALID


def _requires_positive(field: str) -> bool:
    return field in {
        "open_price",
        "high_price",
        "low_price",
        "close_price",
        "history.close_price",
        "market_cap",
        "revenue",
        "equity",
        "assets",
        "trading_value",
        "history.trading_value",
    }


def _allows_negative(field: str) -> bool:
    return field in {
        "operating_income",
        "net_income",
        "foreign_net_buy",
        "institution_net_buy",
    }


def _average(*values: Decimal) -> Decimal:
    if not values:
        return Decimal("0")
    return sum(values, Decimal("0")) / Decimal(len(values))


def _clamp(value: Decimal) -> Decimal:
    return max(Decimal("0"), min(Decimal("1"), value))


def _clamp_signed(value: Decimal) -> Decimal:
    return max(Decimal("-1"), min(Decimal("1"), value))


def _q(value: Decimal) -> Decimal:
    return value.quantize(_QUANT, rounding=ROUND_HALF_UP)


def _value_reason(score: Decimal) -> FactorReasonCode:
    if score >= Decimal("0.65"):
        return FactorReasonCode.VALUE_ATTRACTIVE
    if score <= Decimal("0.35"):
        return FactorReasonCode.VALUE_EXPENSIVE
    return FactorReasonCode.VALUE_NEUTRAL


def _momentum_reason(momentum_return: Decimal) -> FactorReasonCode:
    if momentum_return >= Decimal("0.03"):
        return FactorReasonCode.MOMENTUM_POSITIVE
    if momentum_return <= Decimal("-0.03"):
        return FactorReasonCode.MOMENTUM_NEGATIVE
    return FactorReasonCode.MOMENTUM_NEUTRAL


def _quality_reason(score: Decimal) -> FactorReasonCode:
    if score >= Decimal("0.60"):
        return FactorReasonCode.QUALITY_STRONG
    return FactorReasonCode.QUALITY_WEAK


def _volatility_reason(
    volatility: Decimal,
    policy: FactorPolicy,
) -> FactorReasonCode:
    if volatility <= policy.favorable_volatility_threshold:
        return FactorReasonCode.LOW_VOLATILITY_FAVORABLE
    return FactorReasonCode.LOW_VOLATILITY_RISKY


def _liquidity_reason(
    average_trading_value: Decimal,
    policy: FactorPolicy,
) -> FactorReasonCode:
    if average_trading_value >= policy.minimum_average_trading_value * 3:
        return FactorReasonCode.LIQUIDITY_STRONG
    return FactorReasonCode.LIQUIDITY_WEAK


def _flow_reason(flow_ratio: Decimal) -> FactorReasonCode:
    if flow_ratio >= Decimal("0.005"):
        return FactorReasonCode.FLOW_POSITIVE
    if flow_ratio <= Decimal("-0.005"):
        return FactorReasonCode.FLOW_NEGATIVE
    return FactorReasonCode.FLOW_NEUTRAL


def _fingerprint_payload(payload: Any) -> str:
    canonical = json.dumps(
        payload,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _output_fingerprint(
    *,
    as_of_date: date,
    universe_snapshot_id: str,
    universe_output_fingerprint: str,
    market_regime: MarketRegimeSnapshot,
    scores: list[FactorScore],
    candidates: list[CandidateFactorEvidence],
    policy: FactorPolicy,
) -> str:
    payload = {
        "schema_version": FACTOR_SCHEMA_VERSION,
        "as_of_date": as_of_date.isoformat(),
        "universe_output_fingerprint": universe_output_fingerprint,
        "market_regime": _market_regime_hash_payload(market_regime),
        "scores": [
            score.model_dump(mode="json")
            for score in sorted(scores, key=lambda item: (item.symbol, item.factor.value))
        ],
        "candidates": [
            _candidate_hash_payload(candidate)
            for candidate in sorted(candidates, key=lambda item: item.rank)
        ],
        "policy": policy.model_dump(mode="json"),
    }
    return _fingerprint_payload(payload)


def _candidate_hash_payload(candidate: CandidateFactorEvidence) -> dict[str, Any]:
    payload = candidate.model_dump(mode="json")
    payload.pop("factor_snapshot_id", None)
    payload.pop("universe_snapshot_id", None)
    evidence = dict(payload.get("evidence") or {})
    evidence.pop("factor_snapshot_id", None)
    payload["evidence"] = evidence
    return payload


def _market_regime_hash_payload(regime: MarketRegimeSnapshot) -> dict[str, Any]:
    payload = regime.model_dump(mode="json")
    payload.pop("created_at", None)
    return payload
