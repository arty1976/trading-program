"""P3-T04 Evidence Assembly Builder.

Combines factor scores, regime classification, and universe metadata
into structured CandidateEvidence objects with lineage fingerprints.
No network calls. Fail-closed on missing upstream lineage.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from backend.utils.evidence.models import (
    EVIDENCE_SCHEMA_VERSION,
    CandidateEvidence,
    EvidenceAssemblyResult,
    EvidenceLineage,
    EvidenceReasonCode,
    EvidenceSignal,
    EvidenceStatus,
    FactorScoreEvidence,
    RegimeEvidence,
    UniverseMemberEvidence,
)


KST = ZoneInfo("Asia/Seoul")


class EvidenceAssemblyError(RuntimeError):
    """Raised when evidence assembly must fail closed."""


class EvidenceAssembler:
    """Assembles candidate evidence from upstream stage outputs.

    Combines:
    - Universe snapshot (tradable tickers, metadata)
    - Factor snapshot (factor scores, candidates)
    - Regime classification (market regime)

    into structured CandidateEvidence objects with lineage fingerprints
    from all upstream stages.

    No network calls. Fail-closed on missing or incomplete upstream lineage.
    """

    def __init__(self, *, strategy_id: str, max_candidates: int = 20) -> None:
        if not strategy_id.strip():
            raise ValueError("strategy_id is required")
        if max_candidates < 1:
            raise ValueError("max_candidates must be at least 1")
        self.strategy_id = strategy_id.strip()
        self.max_candidates = max_candidates

    def assemble(
        self,
        *,
        universe_snapshot_id: str,
        universe_output_fingerprint: str,
        universe_members: list[dict[str, Any]],
        factor_snapshot_id: str,
        factor_output_fingerprint: str,
        factor_candidates: list[dict[str, Any]],
        regime: str,
        regime_score: Decimal | float | str,
        regime_reason_codes: list[str],
        regime_evidence: dict[str, Any] | None = None,
        regime_snapshot_id: str | None = None,
        regime_output_fingerprint: str | None = None,
        as_of_date: date | None = None,
        now: datetime | None = None,
        trading_mode: str = "dry_run",
    ) -> EvidenceAssemblyResult:
        """Assemble candidate evidence from upstream stage outputs.

        Args:
            universe_snapshot_id: Universe snapshot identifier.
            universe_output_fingerprint: Universe output SHA-256 fingerprint.
            universe_members: List of universe member dicts with symbol, name, market, etc.
            factor_snapshot_id: Factor snapshot identifier.
            factor_output_fingerprint: Factor output SHA-256 fingerprint.
            factor_candidates: List of factor candidate dicts with symbol, rank, scores, etc.
            regime: Market regime classification (RISK_ON, NEUTRAL, RISK_OFF, CRISIS).
            regime_score: Regime score (-1 to 1).
            regime_reason_codes: Reason codes for regime classification.
            regime_evidence: Additional regime evidence dict.
            regime_snapshot_id: Optional regime snapshot identifier.
            regime_output_fingerprint: Optional regime output fingerprint.
            as_of_date: Target date for evidence.
            now: Optional timestamp override for deterministic testing.
            trading_mode: Current trading mode.

        Returns:
            EvidenceAssemblyResult with VALID signal and candidates,
            or NO_TRADE signal on failure.
        """
        del as_of_date, trading_mode  # reserved for future use
        assembled_at = (now or datetime.now(KST)).astimezone(KST)

        # Validate lineage inputs
        lineage_errors = self._validate_lineage_inputs(
            universe_snapshot_id=universe_snapshot_id,
            universe_output_fingerprint=universe_output_fingerprint,
            factor_snapshot_id=factor_snapshot_id,
            factor_output_fingerprint=factor_output_fingerprint,
        )
        if lineage_errors:
            return self._no_trade_result(
                reason=f"Missing upstream lineage: {'; '.join(lineage_errors)}",
                reason_codes=[EvidenceReasonCode.LINEAGE_MISSING],
                assembled_at=assembled_at,
            )

        # Build universe member lookup
        member_by_symbol: dict[str, dict[str, Any]] = {}
        for member in universe_members:
            symbol = str(member.get("symbol", ""))
            if symbol:
                member_by_symbol[symbol] = member

        if not member_by_symbol:
            return self._no_trade_result(
                reason="No universe members provided",
                reason_codes=[EvidenceReasonCode.UNIVERSE_NOT_PASS],
                assembled_at=assembled_at,
            )

        # Build regime evidence
        try:
            regime_ev = RegimeEvidence(
                regime=str(regime),
                regime_score=Decimal(str(regime_score)),
                reason_codes=list(regime_reason_codes),
                evidence=regime_evidence or {},
            )
        except Exception as exc:
            return self._no_trade_result(
                reason=f"Invalid regime evidence: {exc}",
                reason_codes=[EvidenceReasonCode.REGIME_NOT_PASS],
                assembled_at=assembled_at,
            )

        # Build base lineage
        base_lineage = EvidenceLineage(
            universe_snapshot_id=universe_snapshot_id,
            universe_output_fingerprint=universe_output_fingerprint,
            factor_snapshot_id=factor_snapshot_id,
            factor_output_fingerprint=factor_output_fingerprint,
            regime_snapshot_id=regime_snapshot_id,
            regime_output_fingerprint=regime_output_fingerprint,
        )

        # Build candidate evidence items
        candidates: list[CandidateEvidence] = []
        errors: list[str] = []

        sorted_candidates = sorted(
            factor_candidates,
            key=lambda c: (int(c.get("rank", 999)), str(c.get("symbol", ""))),
        )[: self.max_candidates]

        for candidate_data in sorted_candidates:
            try:
                candidate = self._build_candidate(
                    candidate_data=candidate_data,
                    member=member_by_symbol.get(
                        str(candidate_data.get("symbol", ""))
                    ),
                    regime=regime_ev,
                    lineage=base_lineage,
                )
                candidates.append(candidate)
            except EvidenceAssemblyError as exc:
                errors.append(str(exc))

        if not candidates:
            return self._no_trade_result(
                reason="No valid candidates assembled from factor and universe data",
                reason_codes=[EvidenceReasonCode.NO_CANDIDATES],
                assembled_at=assembled_at,
                errors=errors,
            )

        # Compute output fingerprint
        output_fingerprint = self._compute_fingerprint(
            candidates=candidates,
            regime=regime_ev,
            lineage=base_lineage,
            strategy_id=self.strategy_id,
        )

        # Update lineage with evidence fingerprint
        full_lineage = base_lineage.model_copy(
            update={"evidence_output_fingerprint": output_fingerprint}
        )

        # Update candidates with full lineage
        candidates = [
            c.model_copy(update={"lineage": full_lineage}) for c in candidates
        ]

        return EvidenceAssemblyResult(
            signal=EvidenceSignal.VALID,
            status=EvidenceStatus.PASS,
            candidates=candidates,
            regime=regime_ev,
            lineage=full_lineage,
            reason_codes=[EvidenceReasonCode.EVIDENCE_ASSEMBLED],
            warnings=[],
            errors=[],
            output_fingerprint=output_fingerprint,
            network_calls=0,
            assembled_at=assembled_at,
        )

    def _build_candidate(
        self,
        *,
        candidate_data: dict[str, Any],
        member: dict[str, Any] | None,
        regime: RegimeEvidence,
        lineage: EvidenceLineage,
    ) -> CandidateEvidence:
        symbol = str(candidate_data.get("symbol", ""))
        if not symbol:
            raise EvidenceAssemblyError("Candidate missing symbol")

        if member is None:
            raise EvidenceAssemblyError(
                f"Candidate {symbol} not found in universe members"
            )

        rank = int(candidate_data.get("rank", 0))
        if rank < 1:
            raise EvidenceAssemblyError(
                f"Candidate {symbol} has invalid rank: {rank}"
            )

        composite_score = Decimal(str(candidate_data.get("composite_score", "0")))

        # Build factor scores
        factor_scores = self._build_factor_scores(candidate_data)
        if not factor_scores:
            raise EvidenceAssemblyError(
                f"Candidate {symbol} has no factor scores"
            )

        name = str(member.get("name", "")).strip()
        if not name:
            raise EvidenceAssemblyError(
                f"Candidate {symbol} has empty name in universe member"
            )
        market = str(member.get("market", "")).strip()
        if not market:
            raise EvidenceAssemblyError(
                f"Candidate {symbol} has empty market in universe member"
            )

        # Build universe member evidence
        universe_member = UniverseMemberEvidence(
            symbol=symbol,
            name=name,
            market=market,
            close_price=self._parse_decimal(member.get("close_price")),
            trading_value=self._parse_decimal(member.get("trading_value")),
            risk_tags=list(member.get("risk_tags", [])),
        )

        # Build reason codes
        reason_codes = list(candidate_data.get("reason_codes", []))
        if not reason_codes:
            reason_codes = ["EVIDENCE_ASSEMBLED"]

        risk_notes = list(candidate_data.get("risk_notes", []))

        evidence = {
            "composite_score": str(composite_score),
            "factor_count": len(factor_scores),
            "universe_market": universe_member.market,
        }

        return CandidateEvidence(
            symbol=symbol,
            name=universe_member.name,
            strategy_id=self.strategy_id,
            rank=rank,
            composite_score=composite_score,
            factor_scores=factor_scores,
            regime=regime,
            universe_member=universe_member,
            reason_codes=reason_codes,
            risk_notes=risk_notes,
            evidence=evidence,
            lineage=lineage,
        )

    def _build_factor_scores(
        self,
        candidate_data: dict[str, Any],
    ) -> list[FactorScoreEvidence]:
        scores: list[FactorScoreEvidence] = []
        raw_scores = candidate_data.get("factor_scores", {})

        if isinstance(raw_scores, dict):
            for factor_name, score_value in raw_scores.items():
                try:
                    scores.append(
                        FactorScoreEvidence(
                            factor_name=str(factor_name),
                            score=Decimal(str(score_value)),
                            reason_codes=[],
                            evidence={},
                        )
                    )
                except Exception:
                    pass
        elif isinstance(raw_scores, list):
            for item in raw_scores:
                if not isinstance(item, dict):
                    continue
                try:
                    scores.append(
                        FactorScoreEvidence(
                            factor_name=str(
                                item.get("factor_name", item.get("factor", ""))
                            ),
                            score=Decimal(str(item.get("score", "0"))),
                            reason_codes=list(item.get("reason_codes", [])),
                            evidence=dict(item.get("evidence", {})),
                        )
                    )
                except Exception:
                    pass

        return scores

    @staticmethod
    def _parse_decimal(value: Any) -> Decimal | None:
        if value is None or value == "":
            return None
        try:
            return Decimal(str(value))
        except Exception:
            return None

    @staticmethod
    def _validate_lineage_inputs(
        *,
        universe_snapshot_id: str,
        universe_output_fingerprint: str,
        factor_snapshot_id: str,
        factor_output_fingerprint: str,
    ) -> list[str]:
        errors: list[str] = []
        if not universe_snapshot_id:
            errors.append("universe_snapshot_id is missing")
        if (
            not universe_output_fingerprint
            or len(universe_output_fingerprint) != 64
        ):
            errors.append("universe_output_fingerprint is missing or invalid")
        if not factor_snapshot_id:
            errors.append("factor_snapshot_id is missing")
        if (
            not factor_output_fingerprint
            or len(factor_output_fingerprint) != 64
        ):
            errors.append("factor_output_fingerprint is missing or invalid")
        return errors

    @staticmethod
    def _compute_fingerprint(
        *,
        candidates: list[CandidateEvidence],
        regime: RegimeEvidence,
        lineage: EvidenceLineage,
        strategy_id: str,
    ) -> str:
        payload = {
            "schema_version": EVIDENCE_SCHEMA_VERSION,
            "strategy_id": strategy_id,
            "candidates": [
                c.model_dump(
                    mode="json",
                    exclude={"lineage": {"evidence_output_fingerprint"}},
                )
                for c in sorted(candidates, key=lambda x: (x.rank, x.symbol))
            ],
            "regime": regime.model_dump(mode="json"),
            "lineage": lineage.model_dump(
                mode="json",
                exclude={"evidence_output_fingerprint"},
            ),
        }
        canonical = json.dumps(
            payload,
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @staticmethod
    def _no_trade_result(
        *,
        reason: str,
        reason_codes: list[EvidenceReasonCode],
        assembled_at: datetime,
        errors: list[str] | None = None,
    ) -> EvidenceAssemblyResult:
        return EvidenceAssemblyResult(
            signal=EvidenceSignal.NO_TRADE,
            status=EvidenceStatus.FAIL,
            reason=reason,
            reason_codes=reason_codes,
            warnings=[],
            errors=errors or [],
            network_calls=0,
            assembled_at=assembled_at,
        )
