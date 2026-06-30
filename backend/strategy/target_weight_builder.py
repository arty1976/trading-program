"""P5E builder for strategy selection and target-weight evidence."""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Decimal, ROUND_DOWN
from typing import Any
from zoneinfo import ZoneInfo

from backend.ai.candidate_evidence_models import (
    AI_DECISION_SCHEMA_ID,
    CandidateEvidencePacket,
    CandidateEvidenceStatus,
)
from backend.data.factor_models import MarketRegime
from backend.deterministic_ids import deterministic_evidence_id
from backend.strategy.target_weight_models import (
    TARGET_WEIGHT_SCHEMA_VERSION,
    AllocationReasonCode,
    PortfolioTargetManifest,
    PortfolioTargetSnapshot,
    PortfolioTargetStatus,
    SizingConstraint,
    StrategyPolicy,
    TargetWeightDecisionEvidence,
    TargetWeightLineage,
    TargetWeightProposal,
    assert_target_weight_safe,
)


KST = ZoneInfo("Asia/Seoul")
WEIGHT_QUANT = Decimal("0.0001")


class TargetWeightBuildError(RuntimeError):
    """Raised when P5E target-weight generation must fail closed."""


class TargetWeightBuilder:
    def __init__(self, policy: StrategyPolicy) -> None:
        self.policy = policy

    def build(
        self,
        *,
        packet: CandidateEvidencePacket,
        as_of_date: date | None = None,
        now: datetime | None = None,
        trading_mode: str = "dry_run",
    ) -> PortfolioTargetSnapshot:
        del trading_mode  # reserved for future mode-specific policy gates
        created_at = (now or datetime.now(KST)).astimezone(KST)
        as_of_date = as_of_date or packet.as_of_date
        self._assert_packet_usable(packet)

        snapshot_id = deterministic_evidence_id(
            "PTG",
            as_of_date,
            {
                "candidate_packet": packet.output_fingerprint,
                "policy": self.policy.model_dump(mode="json"),
            },
        )
        base_lineage = TargetWeightLineage(
            candidate_packet_id=packet.packet_id,
            candidate_output_fingerprint=packet.output_fingerprint,
            universe_snapshot_id=packet.lineage.universe_snapshot_id,
            universe_output_fingerprint=packet.lineage.universe_output_fingerprint,
            factor_snapshot_id=packet.lineage.factor_snapshot_id,
            factor_output_fingerprint=packet.lineage.factor_output_fingerprint,
            target_snapshot_id=snapshot_id,
        )
        selected = sorted(packet.items, key=lambda item: (item.rank, item.symbol))[
            : self.policy.max_candidates
        ]
        if not selected:
            raise TargetWeightBuildError(AllocationReasonCode.NO_TARGET_CANDIDATES.value)

        proposals = _allocate_proposals(
            selected=selected,
            strategy_id=self.policy.strategy_id,
            constraints=self.policy.constraints,
            regime=packet.market_regime.regime,
            lineage=base_lineage,
            allow_zero_weight_proposals=self.policy.allow_zero_weight_proposals,
        )
        if not proposals:
            raise TargetWeightBuildError(AllocationReasonCode.NO_TARGET_CANDIDATES.value)

        output_fingerprint = _output_fingerprint(
            as_of_date=as_of_date,
            strategy_id=self.policy.strategy_id,
            regime=packet.market_regime.regime,
            proposals=proposals,
            lineage=base_lineage,
            constraints=self.policy.constraints,
        )
        lineage = base_lineage.model_copy(
            update={"target_output_fingerprint": output_fingerprint}
        )
        proposals = [
            proposal.model_copy(update={"lineage": lineage}) for proposal in proposals
        ]
        decision_evidence = [
            _decision_evidence(
                snapshot_id=snapshot_id,
                proposal=proposal,
                lineage=lineage,
            )
            for proposal in proposals
        ]
        target_weight_sum = _quantize(
            sum((proposal.target_weight for proposal in proposals), Decimal("0"))
        )
        cash_weight = _quantize(Decimal("1") - target_weight_sum)
        reason_counts = Counter(
            code.value
            for proposal in proposals
            for code in proposal.allocation_reason_codes
        )
        manifest = PortfolioTargetManifest(
            snapshot_id=snapshot_id,
            strategy_id=self.policy.strategy_id,
            as_of_date=as_of_date,
            created_at=created_at,
            status=PortfolioTargetStatus.PASS,
            candidate_packet_id=packet.packet_id,
            candidate_output_fingerprint=packet.output_fingerprint,
            proposal_count=len(proposals),
            target_weight_sum=target_weight_sum,
            cash_weight=cash_weight,
            market_regime=packet.market_regime.regime,
            output_fingerprint=output_fingerprint,
            reason_counts=dict(sorted(reason_counts.items())),
            constraints=self.policy.constraints.model_dump(mode="json"),
            network_calls=packet.manifest.network_calls,
        )
        snapshot = PortfolioTargetSnapshot(
            snapshot_id=snapshot_id,
            strategy_id=self.policy.strategy_id,
            as_of_date=as_of_date,
            created_at=created_at,
            status=PortfolioTargetStatus.PASS,
            market_regime=packet.market_regime.regime,
            proposals=proposals,
            decision_evidence=decision_evidence,
            target_weight_sum=target_weight_sum,
            cash_weight=cash_weight,
            constraints=self.policy.constraints,
            lineage=lineage,
            output_fingerprint=output_fingerprint,
            manifest=manifest,
        )
        assert_target_weight_safe(snapshot.model_dump(mode="json"))
        return snapshot

    @staticmethod
    def _assert_packet_usable(packet: CandidateEvidencePacket) -> None:
        if packet.status is not CandidateEvidenceStatus.PASS:
            raise TargetWeightBuildError(
                AllocationReasonCode.CANDIDATE_EVIDENCE_NOT_PASS.value
            )
        if packet.warnings or packet.errors:
            raise TargetWeightBuildError(
                AllocationReasonCode.CANDIDATE_EVIDENCE_NOT_PASS.value
            )
        if packet.market_regime.regime is MarketRegime.CRISIS:
            raise TargetWeightBuildError(
                AllocationReasonCode.MARKET_REGIME_CRISIS.value
            )
        if packet.manifest.status is not CandidateEvidenceStatus.PASS:
            raise TargetWeightBuildError(
                AllocationReasonCode.CANDIDATE_EVIDENCE_NOT_PASS.value
            )
        if packet.manifest.network_calls != 0:
            raise TargetWeightBuildError(
                f"{AllocationReasonCode.CANDIDATE_EVIDENCE_NOT_PASS.value}:network_calls"
            )
        if packet.lineage.packet_output_fingerprint != packet.output_fingerprint:
            raise TargetWeightBuildError(AllocationReasonCode.LINEAGE_NOT_PASS.value)
        for item in packet.items:
            if item.lineage.packet_output_fingerprint != packet.output_fingerprint:
                raise TargetWeightBuildError(AllocationReasonCode.LINEAGE_NOT_PASS.value)
            if item.regime_context.regime != packet.market_regime.regime:
                raise TargetWeightBuildError(AllocationReasonCode.LINEAGE_NOT_PASS.value)


def _allocate_proposals(
    *,
    selected,
    strategy_id: str,
    constraints: SizingConstraint,
    regime: MarketRegime,
    lineage: TargetWeightLineage,
    allow_zero_weight_proposals: bool,
) -> list[TargetWeightProposal]:
    gross_cap = constraints.gross_cap_for(regime)
    available_weight = min(gross_cap, Decimal("1") - constraints.min_cash_weight)
    score_total = sum((item.composite_score for item in selected), Decimal("0"))
    if score_total <= 0:
        score_total = Decimal(len(selected))

    sector_weights: defaultdict[str, Decimal] = defaultdict(Decimal)
    theme_weights: defaultdict[str, Decimal] = defaultdict(Decimal)
    proposals: list[TargetWeightProposal] = []

    for item in selected:
        score_share = (
            item.composite_score / score_total
            if score_total > 0
            else Decimal("1") / Decimal(len(selected))
        )
        desired = _quantize(available_weight * score_share)
        sector = _sector_for(item)
        theme = _theme_for(item)
        trading_value = _trading_value_for(item)
        liquidity_cap = _quantize(
            (
                trading_value
                * constraints.liquidity_cap_pct_of_trading_value
                / constraints.portfolio_value_krw
            )
            if trading_value > 0
            else Decimal("0")
        )
        sector_remaining = max(
            Decimal("0"),
            constraints.max_sector_weight - sector_weights[sector],
        )
        theme_remaining = max(
            Decimal("0"),
            constraints.max_theme_weight - theme_weights[theme],
        )
        maximum_target_weight = _quantize(
            min(
                constraints.max_position_weight,
                liquidity_cap,
                sector_remaining,
                theme_remaining,
                available_weight,
            )
        )
        target_weight = _quantize(min(desired, maximum_target_weight))
        reason_codes = {
            AllocationReasonCode.SCORE_RANK_ALLOCATION,
            AllocationReasonCode.REGIME_GROSS_EXPOSURE_CAP,
            AllocationReasonCode.MIN_CASH_BUFFER_RESERVED,
            AllocationReasonCode.TARGET_WEIGHT_EVIDENCE_READY,
        }
        if desired > constraints.max_position_weight:
            reason_codes.add(AllocationReasonCode.POSITION_MAX_WEIGHT_CAP)
        if desired > liquidity_cap:
            reason_codes.add(AllocationReasonCode.LIQUIDITY_CAP_APPLIED)
        if desired > sector_remaining:
            reason_codes.add(AllocationReasonCode.SECTOR_CONCENTRATION_CAP)
        if desired > theme_remaining:
            reason_codes.add(AllocationReasonCode.THEME_CONCENTRATION_CAP)
        if target_weight == 0:
            reason_codes.add(AllocationReasonCode.TARGET_WEIGHT_ZERO)
            if not allow_zero_weight_proposals:
                continue

        sector_weights[sector] += target_weight
        theme_weights[theme] += target_weight
        proposals.append(
            TargetWeightProposal(
                symbol=item.symbol,
                name=item.name,
                strategy_id=strategy_id,
                rank=item.rank,
                composite_score=item.composite_score,
                target_weight=target_weight,
                maximum_target_weight=maximum_target_weight,
                sector=sector,
                theme=theme,
                allocation_reason_codes=sorted(reason_codes, key=lambda code: code.value),
                source_reason_codes=item.reason_codes,
                risk_notes=item.risk_notes,
                evidence={
                    "desired_weight_before_caps": desired,
                    "available_weight": available_weight,
                    "gross_cap": gross_cap,
                    "min_cash_weight": constraints.min_cash_weight,
                    "liquidity_cap_weight": liquidity_cap,
                    "trading_value": trading_value,
                    "sector_weight_before": sector_weights[sector] - target_weight,
                    "theme_weight_before": theme_weights[theme] - target_weight,
                    "candidate_rank": item.rank,
                    "candidate_composite_score": item.composite_score,
                },
                lineage=lineage,
            )
        )
    return proposals


def _decision_evidence(
    *,
    snapshot_id: str,
    proposal: TargetWeightProposal,
    lineage: TargetWeightLineage,
) -> TargetWeightDecisionEvidence:
    output_contract = {
        "schema_id": AI_DECISION_SCHEMA_ID,
        "validator": "AIDecisionValidator",
        "target_weight_min": Decimal("0"),
        "target_weight_max": proposal.maximum_target_weight,
        "suggested_target_weight": proposal.target_weight,
        "allowed_reason_codes": proposal.source_reason_codes,
        "executable_trade_fields_allowed": False,
    }
    return TargetWeightDecisionEvidence(
        evidence_id=f"{snapshot_id}-{proposal.symbol}-{proposal.rank}",
        snapshot_id=snapshot_id,
        symbol=proposal.symbol,
        strategy_id=proposal.strategy_id,
        suggested_target_weight=proposal.target_weight,
        maximum_target_weight=proposal.maximum_target_weight,
        allowed_reason_codes=proposal.source_reason_codes,
        allocation_reason_codes=proposal.allocation_reason_codes,
        output_contract=output_contract,
        instructions=[
            "Use this target-weight evidence only as a bounded portfolio target.",
            "Do not create executable trade fields or broker identifiers.",
            "Any future AI decision must still pass AIDecisionValidator and Risk Guard.",
            "Do not call OMS, KIS, OpenRouter, Telegram, or external network APIs.",
        ],
        lineage=lineage,
    )


def _sector_for(item) -> str:
    evidence = item.evidence or {}
    universe_member = evidence.get("universe_member") or {}
    sector = evidence.get("sector") or universe_member.get("sector") or universe_member.get("market")
    return str(sector or "UNCLASSIFIED").strip().upper()


def _theme_for(item) -> str:
    evidence = item.evidence or {}
    universe_member = evidence.get("universe_member") or {}
    risk_tags = universe_member.get("risk_tags") or []
    if isinstance(risk_tags, list) and risk_tags:
        return str(risk_tags[0]).strip().upper()
    return str(evidence.get("theme") or "UNCLASSIFIED").strip().upper()


def _trading_value_for(item) -> Decimal:
    evidence = item.evidence or {}
    universe_member = evidence.get("universe_member") or {}
    raw_value = universe_member.get("trading_value")
    if raw_value is None:
        return Decimal("0")
    return Decimal(str(raw_value))


def _quantize(value: Decimal) -> Decimal:
    if value <= 0:
        return Decimal("0.0000")
    return Decimal(str(value)).quantize(WEIGHT_QUANT, rounding=ROUND_DOWN)


def _output_fingerprint(
    *,
    as_of_date: date,
    strategy_id: str,
    regime: MarketRegime,
    proposals: list[TargetWeightProposal],
    lineage: TargetWeightLineage,
    constraints: SizingConstraint,
) -> str:
    payload = {
        "schema_version": TARGET_WEIGHT_SCHEMA_VERSION,
        "strategy_id": strategy_id,
        "as_of_date": as_of_date.isoformat(),
        "market_regime": regime.value,
        "proposals": [
            _hash_proposal(proposal)
            for proposal in sorted(proposals, key=lambda row: (row.rank, row.symbol))
        ],
        "lineage": lineage.model_dump(
            mode="json",
            exclude={"target_snapshot_id", "target_output_fingerprint"},
        ),
        "constraints": constraints.model_dump(mode="json"),
    }
    canonical = json.dumps(
        payload,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _hash_proposal(proposal: TargetWeightProposal) -> dict[str, Any]:
    payload = proposal.model_dump(mode="json")
    payload["lineage"].pop("target_snapshot_id", None)
    payload["lineage"].pop("target_output_fingerprint", None)
    return payload
