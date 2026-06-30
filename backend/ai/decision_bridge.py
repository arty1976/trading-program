"""P5F bridge between P5E target-weight evidence and AI Decision Validator."""

from __future__ import annotations

import json
from datetime import datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import ValidationError

from backend.ai.decision_bridge_models import (
    AI_DECISION_SCHEMA_ID,
    AIDecisionBridgeReasonCode,
    AIDecisionBridgeResult,
    AIDecisionBridgeStatus,
    AIDecisionInputItem,
    AIDecisionInputPacket,
    TargetWeightBoundedDecision,
    assert_decision_bridge_safe,
)
from backend.ai.validator import AIDecisionValidator
from backend.data.factor_models import MarketRegime
from backend.deterministic_ids import deterministic_evidence_id
from backend.strategy.target_weight_models import (
    PortfolioTargetSnapshot,
    PortfolioTargetStatus,
    TargetWeightDecisionEvidence,
    TargetWeightProposal,
)


KST = ZoneInfo("Asia/Seoul")
BRIDGE_DECISION_FIELDS = {
    "symbol",
    "name",
    "strategy_id",
    "decision",
    "confidence",
    "target_weight",
    "max_order_value",
    "reason_codes",
    "risk_notes",
    "invalidate_if",
    "reason_text",
    "valid_until",
    "lineage",
    "bridge_status",
    "bridge_reason_codes",
}
VALIDATOR_SAFE_FIELDS = set()
ALLOWED_AI_OUTPUT_FIELDS = BRIDGE_DECISION_FIELDS | VALIDATOR_SAFE_FIELDS


class AIDecisionBridgeError(RuntimeError):
    """Raised when bridge setup must fail closed."""


def build_ai_decision_input_packet(
    portfolio_target_snapshot: PortfolioTargetSnapshot,
    *,
    now: datetime | None = None,
) -> AIDecisionInputPacket:
    created_at = (now or datetime.now(KST)).astimezone(KST)
    _assert_snapshot_usable(portfolio_target_snapshot)
    packet_id = deterministic_evidence_id(
        "AIB",
        portfolio_target_snapshot.as_of_date,
        {
            "target_snapshot": portfolio_target_snapshot.output_fingerprint,
            "strategy_id": portfolio_target_snapshot.strategy_id,
        },
    )
    evidence_by_symbol = {
        item.symbol: item for item in portfolio_target_snapshot.decision_evidence
    }
    decision_items = [
        _input_item(
            proposal=proposal,
            decision_evidence=evidence_by_symbol[proposal.symbol],
        )
        for proposal in sorted(
            portfolio_target_snapshot.proposals,
            key=lambda item: (item.rank, item.symbol),
        )
    ]
    output_contract = {
        "schema_id": AI_DECISION_SCHEMA_ID,
        "validator": "AIDecisionValidator",
        "strategy_id": portfolio_target_snapshot.strategy_id,
        "target_snapshot_id": portfolio_target_snapshot.snapshot_id,
        "target_output_fingerprint": portfolio_target_snapshot.output_fingerprint,
        "network_calls_allowed": False,
        "executable_trade_fields_allowed": False,
        "ai_response_persistence_allowed": False,
    }
    packet = AIDecisionInputPacket(
        packet_id=packet_id,
        strategy_id=portfolio_target_snapshot.strategy_id,
        as_of_date=portfolio_target_snapshot.as_of_date,
        created_at=created_at,
        market_regime=portfolio_target_snapshot.market_regime,
        allowed_symbols=[item.symbol for item in decision_items],
        decision_items=decision_items,
        lineage=portfolio_target_snapshot.lineage,
        output_contract=output_contract,
        network_calls=0,
    )
    assert_decision_bridge_safe(packet.model_dump(mode="json"))
    return packet


def validate_ai_decision_against_target(
    ai_decision_json: dict[str, Any] | str,
    portfolio_target_snapshot: PortfolioTargetSnapshot,
) -> AIDecisionBridgeResult:
    try:
        _assert_snapshot_usable(portfolio_target_snapshot)
        raw_decision = _parse_safe_decision(ai_decision_json)
        decision = TargetWeightBoundedDecision.model_validate(
            {
                key: value
                for key, value in raw_decision.items()
                if key in BRIDGE_DECISION_FIELDS
            }
        )
        proposal = _proposal_for_symbol(portfolio_target_snapshot, decision.symbol)
        evidence = _evidence_for_symbol(portfolio_target_snapshot, decision.symbol)
        _assert_decision_matches_target(
            decision=decision,
            proposal=proposal,
            decision_evidence=evidence,
            snapshot=portfolio_target_snapshot,
        )
    except AIDecisionBridgeError as exc:
        code = _reason_from_error(exc)
        return _fail_result(
            code=code,
            error=str(exc),
            snapshot=portfolio_target_snapshot,
            raw_decision=ai_decision_json,
        )
    except ValidationError as exc:
        return _fail_result(
            code=AIDecisionBridgeReasonCode.AI_VALIDATOR_REJECTED,
            error=f"Bridge decision schema invalid: {exc.errors()[0]['msg']}",
            snapshot=portfolio_target_snapshot,
            raw_decision=ai_decision_json,
        )
    except ValueError as exc:
        code = _reason_from_value_error(exc)
        return _fail_result(
            code=code,
            error=str(exc),
            snapshot=portfolio_target_snapshot,
            raw_decision=ai_decision_json,
        )

    return AIDecisionBridgeResult(
        status=AIDecisionBridgeStatus.PASS,
        decision=decision,
        reason_codes=[AIDecisionBridgeReasonCode.DECISION_BRIDGE_PASS],
        network_calls=0,
        safe_event=_safe_event(
            snapshot=portfolio_target_snapshot,
            status=AIDecisionBridgeStatus.PASS,
            reason_codes=[AIDecisionBridgeReasonCode.DECISION_BRIDGE_PASS],
            symbol=decision.symbol,
            target_weight=decision.target_weight,
        ),
    )


def bridge_ai_decision_to_validator(
    ai_decision_json: dict[str, Any] | str,
    portfolio_target_snapshot: PortfolioTargetSnapshot,
    validator: AIDecisionValidator,
) -> AIDecisionBridgeResult:
    bridge_result = validate_ai_decision_against_target(
        ai_decision_json,
        portfolio_target_snapshot,
    )
    if bridge_result.status is not AIDecisionBridgeStatus.PASS:
        return bridge_result

    assert bridge_result.decision is not None
    validator_payload = _validator_payload(ai_decision_json)
    validator_result = validator.evaluate(
        validator_payload,
        expected_symbol=bridge_result.decision.symbol,
    )
    if validator_result.status == "FAIL" or not validator_result.is_allowed:
        return AIDecisionBridgeResult(
            status=AIDecisionBridgeStatus.FAIL,
            decision=bridge_result.decision,
            reason_codes=[AIDecisionBridgeReasonCode.AI_VALIDATOR_REJECTED],
            errors=[validator_result.reason or "AI Decision Validator rejected decision"],
            network_calls=0,
            validator_result=validator_result,
            safe_event=_safe_event(
                snapshot=portfolio_target_snapshot,
                status=AIDecisionBridgeStatus.FAIL,
                reason_codes=[AIDecisionBridgeReasonCode.AI_VALIDATOR_REJECTED],
                symbol=bridge_result.decision.symbol,
                target_weight=bridge_result.decision.target_weight,
            ),
        )
    return AIDecisionBridgeResult(
        status=AIDecisionBridgeStatus.PASS,
        decision=bridge_result.decision,
        reason_codes=[AIDecisionBridgeReasonCode.DECISION_BRIDGE_PASS],
        warnings=validator_result.warnings,
        network_calls=0,
        validator_result=validator_result,
        safe_event=_safe_event(
            snapshot=portfolio_target_snapshot,
            status=AIDecisionBridgeStatus.PASS,
            reason_codes=[AIDecisionBridgeReasonCode.DECISION_BRIDGE_PASS],
            symbol=bridge_result.decision.symbol,
            target_weight=bridge_result.decision.target_weight,
        ),
    )


def _assert_snapshot_usable(snapshot: PortfolioTargetSnapshot) -> None:
    if snapshot.status is not PortfolioTargetStatus.PASS:
        raise AIDecisionBridgeError(
            AIDecisionBridgeReasonCode.TARGET_SNAPSHOT_NOT_PASS.value
        )
    if snapshot.warnings or snapshot.errors:
        raise AIDecisionBridgeError(
            AIDecisionBridgeReasonCode.TARGET_SNAPSHOT_NOT_PASS.value
        )
    if snapshot.market_regime is MarketRegime.CRISIS:
        raise AIDecisionBridgeError(
            AIDecisionBridgeReasonCode.MARKET_REGIME_CRISIS.value
        )
    if snapshot.manifest.status is not PortfolioTargetStatus.PASS:
        raise AIDecisionBridgeError(
            AIDecisionBridgeReasonCode.TARGET_SNAPSHOT_NOT_PASS.value
        )
    if snapshot.manifest.network_calls != 0:
        raise AIDecisionBridgeError(
            AIDecisionBridgeReasonCode.UPSTREAM_NETWORK_CALLS_NOT_ZERO.value
        )
    if snapshot.lineage.target_output_fingerprint != snapshot.output_fingerprint:
        raise AIDecisionBridgeError(AIDecisionBridgeReasonCode.LINEAGE_MISMATCH.value)
    for proposal in snapshot.proposals:
        if proposal.lineage != snapshot.lineage:
            raise AIDecisionBridgeError(AIDecisionBridgeReasonCode.LINEAGE_MISMATCH.value)
    for evidence in snapshot.decision_evidence:
        if evidence.lineage != snapshot.lineage:
            raise AIDecisionBridgeError(AIDecisionBridgeReasonCode.LINEAGE_MISMATCH.value)


def _input_item(
    *,
    proposal: TargetWeightProposal,
    decision_evidence: TargetWeightDecisionEvidence,
) -> AIDecisionInputItem:
    if proposal.symbol != decision_evidence.symbol:
        raise AIDecisionBridgeError(AIDecisionBridgeReasonCode.LINEAGE_MISMATCH.value)
    return AIDecisionInputItem(
        symbol=proposal.symbol,
        name=proposal.name,
        rank=proposal.rank,
        suggested_target_weight=decision_evidence.suggested_target_weight,
        maximum_target_weight=decision_evidence.maximum_target_weight,
        allowed_reason_codes=decision_evidence.allowed_reason_codes,
        allocation_reason_codes=decision_evidence.allocation_reason_codes,
        source_factor_reason_codes=proposal.source_reason_codes,
        risk_notes=proposal.risk_notes,
        evidence_summary={
            "sector": proposal.sector,
            "theme": proposal.theme,
            "target_weight": proposal.target_weight,
            "maximum_target_weight": proposal.maximum_target_weight,
            "allocation_reason_codes": [
                code.value for code in proposal.allocation_reason_codes
            ],
        },
        lineage=proposal.lineage,
    )


def _parse_safe_decision(ai_decision_json: dict[str, Any] | str) -> dict[str, Any]:
    if isinstance(ai_decision_json, str):
        try:
            parsed = json.loads(ai_decision_json)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Malformed AI decision JSON: {exc.msg}") from exc
    elif isinstance(ai_decision_json, dict):
        parsed = dict(ai_decision_json)
    else:
        raise ValueError("AI decision must be a dictionary or JSON object string")
    if not isinstance(parsed, dict):
        raise ValueError("AI decision JSON must decode to an object")
    assert_decision_bridge_safe(parsed)
    unknown = sorted(set(parsed) - ALLOWED_AI_OUTPUT_FIELDS)
    if unknown:
        raise ValueError(f"AI decision contains unsupported fields: {unknown}")
    return parsed


def _proposal_for_symbol(
    snapshot: PortfolioTargetSnapshot,
    symbol: str,
) -> TargetWeightProposal:
    proposals = {item.symbol: item for item in snapshot.proposals}
    try:
        return proposals[symbol]
    except KeyError as exc:
        raise AIDecisionBridgeError(
            AIDecisionBridgeReasonCode.SYMBOL_NOT_ALLOWED.value
        ) from exc


def _evidence_for_symbol(
    snapshot: PortfolioTargetSnapshot,
    symbol: str,
) -> TargetWeightDecisionEvidence:
    evidence_by_symbol = {item.symbol: item for item in snapshot.decision_evidence}
    try:
        return evidence_by_symbol[symbol]
    except KeyError as exc:
        raise AIDecisionBridgeError(
            AIDecisionBridgeReasonCode.SYMBOL_NOT_ALLOWED.value
        ) from exc


def _assert_decision_matches_target(
    *,
    decision: TargetWeightBoundedDecision,
    proposal: TargetWeightProposal,
    decision_evidence: TargetWeightDecisionEvidence,
    snapshot: PortfolioTargetSnapshot,
) -> None:
    if decision.strategy_id != snapshot.strategy_id:
        raise AIDecisionBridgeError(AIDecisionBridgeReasonCode.STRATEGY_MISMATCH.value)
    if decision.lineage != snapshot.lineage:
        raise AIDecisionBridgeError(AIDecisionBridgeReasonCode.LINEAGE_MISMATCH.value)
    if decision.target_weight > decision_evidence.maximum_target_weight:
        raise AIDecisionBridgeError(
            AIDecisionBridgeReasonCode.TARGET_WEIGHT_EXCEEDS_BOUND.value
        )
    allowed = set(decision_evidence.allowed_reason_codes)
    if not set(decision.reason_codes).issubset(allowed):
        raise AIDecisionBridgeError(
            AIDecisionBridgeReasonCode.REASON_CODE_NOT_ALLOWED.value
        )
    if proposal.maximum_target_weight != decision_evidence.maximum_target_weight:
        raise AIDecisionBridgeError(AIDecisionBridgeReasonCode.LINEAGE_MISMATCH.value)


def _validator_payload(ai_decision_json: dict[str, Any] | str) -> dict[str, Any]:
    payload = _parse_safe_decision(ai_decision_json)
    payload.pop("strategy_id", None)
    payload.pop("lineage", None)
    payload.pop("bridge_status", None)
    payload.pop("bridge_reason_codes", None)
    return payload


def _fail_result(
    *,
    code: AIDecisionBridgeReasonCode,
    error: str,
    snapshot: PortfolioTargetSnapshot,
    raw_decision: dict[str, Any] | str | None = None,
) -> AIDecisionBridgeResult:
    symbol, target_weight = _safe_decision_summary(raw_decision)
    return AIDecisionBridgeResult(
        status=AIDecisionBridgeStatus.FAIL,
        reason_codes=[code],
        errors=[error],
        network_calls=0,
        safe_event=_safe_event(
            snapshot=snapshot,
            status=AIDecisionBridgeStatus.FAIL,
            reason_codes=[code],
            symbol=symbol,
            target_weight=target_weight,
        ),
    )


def _safe_decision_summary(
    raw_decision: dict[str, Any] | str | None,
) -> tuple[str | None, Decimal | None]:
    if not isinstance(raw_decision, dict):
        return None, None
    symbol = raw_decision.get("symbol")
    target = raw_decision.get("target_weight")
    safe_symbol = symbol if isinstance(symbol, str) else None
    try:
        safe_target = Decimal(str(target)) if target is not None else None
    except Exception:
        safe_target = None
    return safe_symbol, safe_target


def _safe_event(
    *,
    snapshot: PortfolioTargetSnapshot,
    status: AIDecisionBridgeStatus,
    reason_codes: list[AIDecisionBridgeReasonCode],
    symbol: str | None,
    target_weight: Decimal | None,
) -> dict[str, Any]:
    event = {
        "schema_version": "p5f.v1.safe_event",
        "status": status.value,
        "reason_codes": [code.value for code in reason_codes],
        "target_snapshot_id": snapshot.snapshot_id,
        "strategy_id": snapshot.strategy_id,
        "as_of_date": snapshot.as_of_date.isoformat(),
        "target_output_fingerprint": snapshot.output_fingerprint,
        "symbol": symbol,
        "target_weight": target_weight,
        "network_calls": 0,
    }
    assert_decision_bridge_safe(event)
    return event


def _reason_from_error(exc: AIDecisionBridgeError) -> AIDecisionBridgeReasonCode:
    message = str(exc)
    for code in AIDecisionBridgeReasonCode:
        if code.value in message:
            return code
    return AIDecisionBridgeReasonCode.AI_VALIDATOR_REJECTED


def _reason_from_value_error(exc: ValueError) -> AIDecisionBridgeReasonCode:
    message = str(exc)
    if "Executable field" in message:
        return AIDecisionBridgeReasonCode.EXECUTABLE_FIELD_FORBIDDEN
    if "Raw response field" in message or "Raw data field" in message:
        return AIDecisionBridgeReasonCode.RAW_RESPONSE_FORBIDDEN
    if "Sensitive field" in message:
        return AIDecisionBridgeReasonCode.SECRET_FIELD_FORBIDDEN
    return AIDecisionBridgeReasonCode.AI_VALIDATOR_REJECTED
