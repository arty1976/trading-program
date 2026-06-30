"""P5D builder for Qwen-safe candidate evidence packets."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from backend.ai.candidate_evidence_models import (
    AI_DECISION_SCHEMA_ID,
    CANDIDATE_EVIDENCE_SCHEMA_VERSION,
    CandidateEvidenceItem,
    CandidateEvidenceManifest,
    CandidateEvidencePacket,
    CandidateEvidenceStatus,
    CandidateEvidenceBlockCode,
    LineageFingerprint,
    MarketRegimeContext,
    QwenDecisionInput,
    assert_safe_evidence,
)
from backend.data.factor_contracts import (
    FactorUnusableError,
    assert_factor_snapshot_usable_for_qwen_candidates,
)
from backend.data.factor_models import (
    FactorName,
    FactorReasonCode,
    FactorSnapshot,
    MarketRegime,
)
from backend.data.universe_contracts import (
    UniverseUnusableError,
    assert_universe_usable_for_qwen_candidates,
)
from backend.data.universe_models import UniverseSnapshot
from backend.deterministic_ids import deterministic_evidence_id


KST = ZoneInfo("Asia/Seoul")


class CandidateEvidenceBuildError(RuntimeError):
    """Raised when P5D candidate evidence must fail closed."""


FACTOR_TO_AI_REASON_CODES: dict[FactorReasonCode, tuple[str, ...]] = {
    FactorReasonCode.VALUE_ATTRACTIVE: ("VALUE_SCORE_HIGH",),
    FactorReasonCode.VALUE_NEUTRAL: (),
    FactorReasonCode.VALUE_EXPENSIVE: ("VALUE_SCORE_LOW",),
    FactorReasonCode.MOMENTUM_POSITIVE: ("POSITIVE_20D_MOMENTUM",),
    FactorReasonCode.MOMENTUM_NEUTRAL: (),
    FactorReasonCode.MOMENTUM_NEGATIVE: ("NEGATIVE_MOMENTUM",),
    FactorReasonCode.QUALITY_STRONG: ("QUALITY_SCORE_HIGH",),
    FactorReasonCode.QUALITY_WEAK: ("QUALITY_SCORE_LOW",),
    FactorReasonCode.LOW_VOLATILITY_FAVORABLE: ("LOW_VOLATILITY_PROFILE",),
    FactorReasonCode.LOW_VOLATILITY_RISKY: ("EXCESSIVE_VOLATILITY",),
    FactorReasonCode.LIQUIDITY_STRONG: ("LIQUIDITY_SUFFICIENT",),
    FactorReasonCode.LIQUIDITY_WEAK: ("LIQUIDITY_INSUFFICIENT",),
    FactorReasonCode.FLOW_POSITIVE: ("TRADING_VALUE_EXPANSION",),
    FactorReasonCode.FLOW_NEUTRAL: (),
    FactorReasonCode.FLOW_NEGATIVE: ("TRADING_VALUE_CONTRACTION",),
    FactorReasonCode.MARKET_REGIME_RISK_ON: ("MARKET_REGIME_RISK_ON",),
    FactorReasonCode.MARKET_REGIME_NEUTRAL: ("MARKET_REGIME_NEUTRAL",),
    FactorReasonCode.MARKET_REGIME_RISK_OFF: ("MARKET_REGIME_RISK_OFF",),
    FactorReasonCode.MARKET_REGIME_CRISIS: ("DATA_ANOMALY_DEFENSIVE",),
}

DEFAULT_INVALIDATE_IF = (
    "DATA_QUALITY_FAILURE",
    "SIGNAL_TTL_EXPIRED",
    "TRADING_VALUE_DROPS_BELOW_THRESHOLD",
    "KOSPI200_FUTURES_TURNS_RISK_OFF",
)


class CandidateEvidenceBuilder:
    def __init__(
        self,
        *,
        strategy_id: str,
        max_candidates: int = 20,
    ) -> None:
        if not strategy_id.strip():
            raise ValueError("strategy_id is required")
        if max_candidates < 1:
            raise ValueError("max_candidates must be at least 1")
        self.strategy_id = strategy_id.strip()
        self.max_candidates = max_candidates

    def build(
        self,
        *,
        universe: UniverseSnapshot,
        factor_snapshot: FactorSnapshot,
        as_of_date: date | None = None,
        now: datetime | None = None,
        trading_mode: str = "dry_run",
    ) -> CandidateEvidencePacket:
        created_at = (now or datetime.now(KST)).astimezone(KST)
        as_of_date = as_of_date or factor_snapshot.as_of_date
        self._assert_inputs(
            universe=universe,
            factor_snapshot=factor_snapshot,
            trading_mode=trading_mode,
        )
        packet_id = deterministic_evidence_id(
            "QEV",
            as_of_date,
            {
                "strategy_id": self.strategy_id,
                "universe": universe.output_fingerprint,
                "factor": factor_snapshot.output_fingerprint,
                "max_candidates": self.max_candidates,
            },
        )
        base_lineage = LineageFingerprint(
            universe_snapshot_id=universe.snapshot_id,
            universe_output_fingerprint=universe.output_fingerprint,
            factor_snapshot_id=factor_snapshot.snapshot_id,
            factor_output_fingerprint=factor_snapshot.output_fingerprint,
        )
        regime_context = _market_regime_context(factor_snapshot)
        member_by_symbol = {member.symbol: member for member in universe.members}
        selected = sorted(
            factor_snapshot.candidates,
            key=lambda item: (item.rank, item.symbol),
        )[: self.max_candidates]
        if not selected:
            raise CandidateEvidenceBuildError(
                CandidateEvidenceBlockCode.NO_CANDIDATES.value
            )

        items = [
            _candidate_item(
                candidate=candidate,
                member=member_by_symbol.get(candidate.symbol),
                strategy_id=self.strategy_id,
                regime_context=regime_context,
                lineage=base_lineage,
            )
            for candidate in selected
        ]
        qwen_inputs = [
            _qwen_input(
                packet_id=packet_id,
                item=item,
                as_of_date=as_of_date,
                created_at=created_at,
                regime_context=regime_context,
                lineage=base_lineage,
            )
            for item in items
        ]
        output_fingerprint = _output_fingerprint(
            as_of_date=as_of_date,
            strategy_id=self.strategy_id,
            items=items,
            qwen_inputs=qwen_inputs,
            regime_context=regime_context,
            lineage=base_lineage,
        )
        lineage = base_lineage.model_copy(
            update={"packet_output_fingerprint": output_fingerprint}
        )
        items = [
            item.model_copy(update={"lineage": lineage})
            for item in items
        ]
        qwen_inputs = [
            input_item.model_copy(
                update={
                    "candidate": items[index],
                    "lineage": lineage,
                }
            )
            for index, input_item in enumerate(qwen_inputs)
        ]
        reason_counts = Counter(
            reason_code for item in items for reason_code in item.reason_codes
        )
        manifest = CandidateEvidenceManifest(
            packet_id=packet_id,
            strategy_id=self.strategy_id,
            as_of_date=as_of_date,
            created_at=created_at,
            status=CandidateEvidenceStatus.PASS,
            item_count=len(items),
            qwen_input_count=len(qwen_inputs),
            output_fingerprint=output_fingerprint,
            lineage=lineage,
            reason_counts=dict(sorted(reason_counts.items())),
            market_regime=regime_context.regime,
            network_calls=factor_snapshot.manifest.network_calls,
        )
        packet = CandidateEvidencePacket(
            packet_id=packet_id,
            strategy_id=self.strategy_id,
            as_of_date=as_of_date,
            created_at=created_at,
            status=CandidateEvidenceStatus.PASS,
            items=items,
            qwen_inputs=qwen_inputs,
            market_regime=regime_context,
            lineage=lineage,
            output_fingerprint=output_fingerprint,
            manifest=manifest,
        )
        assert_safe_evidence(packet.model_dump(mode="json"))
        return packet

    @staticmethod
    def _assert_inputs(
        *,
        universe: UniverseSnapshot,
        factor_snapshot: FactorSnapshot,
        trading_mode: str,
    ) -> None:
        try:
            assert_universe_usable_for_qwen_candidates(
                universe,
                trading_mode=trading_mode,
            )
        except UniverseUnusableError as exc:
            raise CandidateEvidenceBuildError(
                f"{CandidateEvidenceBlockCode.UNIVERSE_NOT_PASS.value}:{exc}"
            ) from exc

        if universe.warnings:
            raise CandidateEvidenceBuildError(
                f"{CandidateEvidenceBlockCode.UNIVERSE_NOT_PASS.value}:warnings present"
            )
        try:
            assert_factor_snapshot_usable_for_qwen_candidates(
                factor_snapshot,
                universe=universe,
                trading_mode=trading_mode,
                allow_crisis_regime=False,
            )
        except FactorUnusableError as exc:
            raise CandidateEvidenceBuildError(
                f"{CandidateEvidenceBlockCode.FACTOR_NOT_PASS.value}:{exc}"
            ) from exc

        if factor_snapshot.warnings:
            raise CandidateEvidenceBuildError(
                f"{CandidateEvidenceBlockCode.FACTOR_NOT_PASS.value}:warnings present"
            )
        if factor_snapshot.market_regime.regime is MarketRegime.CRISIS:
            raise CandidateEvidenceBuildError(
                CandidateEvidenceBlockCode.MARKET_REGIME_CRISIS.value
            )


def _market_regime_context(factor_snapshot: FactorSnapshot) -> MarketRegimeContext:
    regime = factor_snapshot.market_regime
    return MarketRegimeContext(
        regime=regime.regime,
        regime_score=regime.regime_score,
        reason_codes=[_regime_ai_reason(regime.regime)],
        evidence={
            "regime_score": regime.regime_score,
            "source_reason_codes": [code.value for code in regime.reason_codes],
            "source_evidence": regime.evidence,
        },
    )


def _candidate_item(
    *,
    candidate,
    member,
    strategy_id: str,
    regime_context: MarketRegimeContext,
    lineage: LineageFingerprint,
) -> CandidateEvidenceItem:
    if member is None:
        raise CandidateEvidenceBuildError(
            f"{CandidateEvidenceBlockCode.UNIVERSE_NOT_PASS.value}:missing member"
        )
    mapped_reasons = _mapped_reason_codes(
        candidate_reason_codes=list(candidate.reason_codes),
        regime=regime_context.regime,
    )
    risk_notes = _risk_notes(member)
    factor_scores = {
        factor: Decimal(str(score))
        for factor, score in candidate.factor_scores.items()
    }
    evidence = {
        "composite_score": candidate.composite_score,
        "factor_snapshot_id": candidate.factor_snapshot_id,
        "universe_snapshot_id": candidate.universe_snapshot_id,
        "source_factor_reason_codes": [
            code.value for code in candidate.reason_codes
        ],
        "source_factor_evidence": candidate.evidence,
        "universe_member": {
            "market": member.market,
            "trade_date": member.trade_date,
            "close_price": member.close_price,
            "trading_value": member.trading_value,
            "risk_tags": member.risk_tags,
        },
    }
    return CandidateEvidenceItem(
        symbol=candidate.symbol,
        name=member.name,
        strategy_id=strategy_id,
        rank=candidate.rank,
        composite_score=candidate.composite_score,
        factor_scores=factor_scores,
        reason_codes=mapped_reasons,
        risk_notes=risk_notes,
        invalidate_if=list(DEFAULT_INVALIDATE_IF),
        regime_context=regime_context,
        evidence=evidence,
        lineage=lineage,
    )


def _qwen_input(
    *,
    packet_id: str,
    item: CandidateEvidenceItem,
    as_of_date: date,
    created_at: datetime,
    regime_context: MarketRegimeContext,
    lineage: LineageFingerprint,
) -> QwenDecisionInput:
    output_contract = {
        "schema_id": AI_DECISION_SCHEMA_ID,
        "required_fields": [
            "symbol",
            "decision",
            "confidence",
            "target_weight",
            "max_order_value",
            "valid_until",
            "reason_codes",
        ],
        "allowed_decisions": ["BUY", "SELL", "HOLD", "REDUCE", "EXIT"],
        "allowed_reason_codes": item.reason_codes,
        "allowed_risk_notes": item.risk_notes,
        "allowed_invalidate_if": item.invalidate_if,
        "validator": "AIDecisionValidator",
    }
    return QwenDecisionInput(
        input_id=f"{packet_id}-{item.symbol}-{item.rank}",
        packet_id=packet_id,
        strategy_id=item.strategy_id,
        as_of_date=as_of_date,
        created_at=created_at,
        candidate=item,
        market_regime=regime_context,
        lineage=lineage,
        output_contract=output_contract,
        instructions=[
            "Use only this evidence packet; do not infer unavailable raw data.",
            "Return exactly one JSON object matching the AI decision schema.",
            "Do not call broker, order, KIS, Telegram, or external network APIs.",
            "This packet is evidence for judgment only and is not an order.",
        ],
    )


def _mapped_reason_codes(
    *,
    candidate_reason_codes: list[FactorReasonCode],
    regime: MarketRegime,
) -> list[str]:
    mapped: list[str] = []
    for code in candidate_reason_codes:
        mapped.extend(FACTOR_TO_AI_REASON_CODES.get(code, ()))
    mapped.append(_regime_ai_reason(regime))
    if not mapped:
        mapped.append("DATA_ANOMALY_DEFENSIVE")
    return sorted(set(mapped))


def _regime_ai_reason(regime: MarketRegime) -> str:
    if regime is MarketRegime.RISK_ON:
        return "MARKET_REGIME_RISK_ON"
    if regime is MarketRegime.NEUTRAL:
        return "MARKET_REGIME_NEUTRAL"
    if regime is MarketRegime.RISK_OFF:
        return "MARKET_REGIME_RISK_OFF"
    return "DATA_ANOMALY_DEFENSIVE"


def _risk_notes(member) -> list[str]:
    notes = ["NO_NEGATIVE_DISCLOSURE_DETECTED"]
    if member.trading_value is not None and Decimal(str(member.trading_value)) > 0:
        notes.append("NEW_BUY_ALLOWED")
    return sorted(set(notes))


def _output_fingerprint(
    *,
    as_of_date: date,
    strategy_id: str,
    items: list[CandidateEvidenceItem],
    qwen_inputs: list[QwenDecisionInput],
    regime_context: MarketRegimeContext,
    lineage: LineageFingerprint,
) -> str:
    payload = {
        "schema_version": CANDIDATE_EVIDENCE_SCHEMA_VERSION,
        "strategy_id": strategy_id,
        "as_of_date": as_of_date.isoformat(),
        "items": [_hash_item(item) for item in sorted(items, key=lambda row: row.rank)],
        "qwen_inputs": [
            _hash_qwen_input(item)
            for item in sorted(qwen_inputs, key=lambda row: row.input_id)
        ],
        "market_regime": regime_context.model_dump(mode="json"),
        "lineage": lineage.model_dump(mode="json", exclude={"packet_output_fingerprint"}),
    }
    canonical = json.dumps(
        payload,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _hash_item(item: CandidateEvidenceItem) -> dict[str, Any]:
    payload = item.model_dump(mode="json")
    _drop_lineage_run_ids(payload["lineage"])
    evidence = dict(payload.get("evidence") or {})
    evidence.pop("factor_snapshot_id", None)
    evidence.pop("universe_snapshot_id", None)
    payload["evidence"] = evidence
    return payload


def _hash_qwen_input(item: QwenDecisionInput) -> dict[str, Any]:
    payload = item.model_dump(mode="json")
    payload.pop("input_id", None)
    payload.pop("packet_id", None)
    payload.pop("created_at", None)
    payload["candidate"] = _hash_item(item.candidate)
    _drop_lineage_run_ids(payload["lineage"])
    return payload


def _drop_lineage_run_ids(lineage: dict[str, Any]) -> None:
    lineage.pop("packet_output_fingerprint", None)
    lineage.pop("universe_snapshot_id", None)
    lineage.pop("factor_snapshot_id", None)
