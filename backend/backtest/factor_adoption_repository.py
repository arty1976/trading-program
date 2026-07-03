"""Append-only P8L factor comparison review and adoption repository."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.backtest.factor_adoption_contracts import (
    assert_adoption_ready,
    assert_comparison_persistable,
    evaluate_comparison_persistence_status,
)
from backend.backtest.factor_adoption_models import (
    ActiveAdoptionResolution,
    AdoptionRevocation,
    FactorComparisonPersistenceReceipt,
    FactorComparisonReview,
    FactorComparisonReviewDecision,
    FactorScoringAdoption,
    StoredFactorComparison,
    adoption_revocation_fingerprint,
    comparison_columns,
    comparison_from_storage_payload,
    comparison_storage_payload,
    factor_adoption_fingerprint,
    factor_ic_columns,
    factor_review_fingerprint,
    policy_from_storage_payload,
    policy_storage_payload,
    seed_result_columns,
)
from backend.backtest.factor_comparison_models import (
    ComparisonStatus,
    FactorScoringComparisonEvidence,
)
from backend.db.models.kis_factor_scoring import (
    KisFactorComparisonFactorIcRecord as FactorIcRow,
    KisFactorComparisonRecord as ComparisonRow,
    KisFactorComparisonReviewRecord as ReviewRow,
    KisFactorComparisonSeedResultRecord as SeedRow,
    KisFactorScoringAdoptionRecord as AdoptionRow,
    KisFactorScoringAdoptionRevocationRecord as RevocationRow,
)


KST = ZoneInfo("Asia/Seoul")
_DIRECT_COMPARISON_KEYS = (
    "comparison_id",
    "schema_version",
    "status",
    "config_fingerprint",
    "baseline_policy_fingerprint",
    "improved_policy_fingerprint",
    "dataset_config_fingerprint",
    "output_fingerprint",
    "seed_count",
    "improved_seed_count",
    "improved_seed_ratio",
    "mean_oos_sharpe_delta",
    "mean_rank_ic_delta",
)
_SEED_KEYS = (
    "seed",
    "dataset_fingerprint",
    "baseline_walkforward_id",
    "improved_walkforward_id",
    "oos_sharpe_delta",
    "rank_ic_delta",
    "baseline_oos_positive_ratio",
    "improved_oos_positive_ratio",
    "baseline_fragile_axis_count",
    "improved_fragile_axis_count",
    "improved",
)
_FACTOR_IC_KEYS = (
    "factor_name",
    "mean_rank_ic",
    "baseline_weight",
    "improved_weight",
    "valid_days",
)
_FALSE_KEYS = (
    "virtual_execution_allowed",
    "order_submission_allowed",
    "hashkey_allowed",
    "signing_allowed",
    "cash_order_allowed",
    "oms_submit_allowed",
    "submitted",
    "order_endpoint_called",
    "signing_endpoint_called",
    "cash_order_endpoint_called",
    "oms_submit_attempted",
    "live_auto_enabled",
    "kis_real_order_enabled",
)


class FactorAdoptionRepositoryError(RuntimeError):
    """Raised for missing, conflicting, or corrupt P8L rows."""


class FactorAdoptionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def record_comparison(
        self,
        evidence: FactorScoringComparisonEvidence,
        *,
        now: datetime,
    ) -> FactorComparisonPersistenceReceipt:
        _aware(now)
        assert_comparison_persistable(evidence)
        existing = await self._comparison_row(evidence.comparison_id)
        if existing is not None:
            if existing.output_fingerprint != evidence.output_fingerprint:
                raise FactorAdoptionRepositoryError(
                    "P8L_COMPARISON_FINGERPRINT_CONFLICT"
                )
            await self.get_comparison(evidence.comparison_id)
            return FactorComparisonPersistenceReceipt(
                comparison_id=evidence.comparison_id,
                output_fingerprint=evidence.output_fingerprint,
                source_status=evidence.status.value,
                stored=False,
                idempotent=True,
            )

        self.session.add(
            ComparisonRow(
                improved_policy_json=policy_storage_payload(evidence.improved_policy),
                evidence_json=comparison_storage_payload(evidence),
                network_calls=evidence.network_calls,
                generated_at=evidence.generated_at,
                created_at=now,
                **comparison_columns(evidence),
                **_false_flags(evidence),
            )
        )
        await self.session.flush()
        for result in evidence.seed_results:
            self.session.add(
                SeedRow(
                    comparison_id=evidence.comparison_id,
                    created_at=now,
                    **seed_result_columns(result),
                )
            )
        for item in evidence.factor_ic_table:
            self.session.add(
                FactorIcRow(
                    comparison_id=evidence.comparison_id,
                    created_at=now,
                    **factor_ic_columns(item),
                )
            )
        await self.session.flush()
        return FactorComparisonPersistenceReceipt(
            comparison_id=evidence.comparison_id,
            output_fingerprint=evidence.output_fingerprint,
            source_status=evidence.status.value,
            stored=True,
            idempotent=False,
        )

    async def get_comparison(
        self, comparison_id: str
    ) -> StoredFactorComparison | None:
        row = await self._comparison_row(comparison_id)
        if row is None:
            return None
        try:
            evidence = comparison_from_storage_payload(dict(row.evidence_json))
            assert_comparison_persistable(evidence)
            columns = comparison_columns(evidence)
            if any(getattr(row, key) != columns[key] for key in _DIRECT_COMPARISON_KEYS):
                raise ValueError("persisted factor comparison column mismatch")
            if any(getattr(row, key) != getattr(evidence, key) for key in _FALSE_KEYS):
                raise ValueError("persisted factor comparison safety flag mismatch")
            policy = policy_from_storage_payload(dict(row.improved_policy_json))
            if policy != evidence.improved_policy:
                raise ValueError("persisted improved policy mismatch")
            expected_seeds = sorted(
                (seed_result_columns(item) for item in evidence.seed_results),
                key=lambda item: item["seed"],
            )
            actual_seeds, seed_times = await self._seed_rows(comparison_id)
            if actual_seeds != expected_seeds:
                raise ValueError("persisted seed rows mismatch")
            expected_ic = sorted(
                (factor_ic_columns(item) for item in evidence.factor_ic_table),
                key=lambda item: item["factor_name"],
            )
            actual_ic, ic_times = await self._factor_ic_rows(comparison_id)
            if actual_ic != expected_ic:
                raise ValueError("persisted factor IC rows mismatch")
            if _instant(row.generated_at) != _instant(evidence.generated_at):
                raise ValueError("persisted factor comparison timestamp mismatch")
            parent_created = _instant(row.created_at)
            if any(value != parent_created for value in (*seed_times, *ic_times)):
                raise ValueError("persisted child-row timestamp mismatch")
        except Exception as exc:
            raise FactorAdoptionRepositoryError(
                "P8L_COMPARISON_REPLAY_MISMATCH"
            ) from exc

        reviews = await self.list_reviews(comparison_id)
        adoptions = await self.list_adoptions(comparison_id)
        revocations: list[AdoptionRevocation] = []
        for adoption in adoptions:
            revocations.extend(await self.list_revocations(adoption.adoption_id))
        return StoredFactorComparison(
            evidence=evidence,
            reviews=reviews,
            adoptions=adoptions,
            revocations=sorted(revocations, key=lambda item: item.revoked_at),
            comparison_status=evaluate_comparison_persistence_status(evidence, reviews),
            persisted_at=_as_kst(row.created_at),
        )

    async def record_review(
        self,
        comparison_id: str,
        *,
        operator_name: str,
        decision: FactorComparisonReviewDecision | str,
        reason: str,
        now: datetime,
    ) -> FactorComparisonReview:
        _aware(now)
        normalized = FactorComparisonReviewDecision(decision)
        payload = {
            "comparison_id": comparison_id,
            "operator_name": operator_name.strip(),
            "decision": normalized.value,
            "reason": reason.strip(),
            "reviewed_at": now,
        }
        review = FactorComparisonReview(
            review_id="FSCR-" + factor_review_fingerprint(payload)[:24],
            **payload,
        )
        existing = await self.session.scalar(
            select(ReviewRow).where(ReviewRow.review_id == review.review_id)
        )
        if existing is not None:
            return self._review_from_row(existing)
        stored = await self.get_comparison(comparison_id)
        if stored is None:
            raise FactorAdoptionRepositoryError("P8L_COMPARISON_NOT_FOUND")
        if (
            normalized is FactorComparisonReviewDecision.APPROVED
            and stored.evidence.status is not ComparisonStatus.IMPROVED
        ):
            raise FactorAdoptionRepositoryError(
                "P8L_SOURCE_NOT_APPROVAL_CANDIDATE"
            )
        self.session.add(
            ReviewRow(
                review_id=review.review_id,
                comparison_id=comparison_id,
                operator_name=review.operator_name,
                decision=review.decision.value,
                reason=review.reason,
                reviewed_at=review.reviewed_at,
                created_at=now,
            )
        )
        await self.session.flush()
        return review

    async def record_adoption(
        self,
        comparison_id: str,
        *,
        operator_name: str,
        reason: str,
        now: datetime,
    ) -> FactorScoringAdoption:
        _aware(now)
        stored = await self.get_comparison(comparison_id)
        if stored is None:
            raise FactorAdoptionRepositoryError("P8L_COMPARISON_NOT_FOUND")
        policy = stored.evidence.improved_policy
        payload = {
            "comparison_id": comparison_id,
            "policy_version": policy.policy_version,
            "policy_fingerprint": stored.evidence.improved_policy_fingerprint,
            "policy": policy,
            "operator_name": operator_name.strip(),
            "reason": reason.strip(),
            "adopted_at": now,
        }
        adoption = FactorScoringAdoption(
            adoption_id="FSA-" + factor_adoption_fingerprint(payload)[:24],
            **payload,
        )
        existing = await self._adoption_row(adoption.adoption_id)
        if existing is not None:
            return self._adoption_from_row(existing)
        assert_adoption_ready(stored)
        if await self._active_adoption_rows():
            raise FactorAdoptionRepositoryError("P8L_ACTIVE_ADOPTION_EXISTS")
        self.session.add(
            AdoptionRow(
                adoption_id=adoption.adoption_id,
                comparison_id=comparison_id,
                policy_version=adoption.policy_version,
                policy_fingerprint=adoption.policy_fingerprint,
                policy_json=policy_storage_payload(adoption.policy),
                operator_name=adoption.operator_name,
                reason=adoption.reason,
                adopted_at=adoption.adopted_at,
                created_at=now,
            )
        )
        await self.session.flush()
        return adoption

    async def record_revocation(
        self,
        adoption_id: str,
        *,
        operator_name: str,
        reason: str,
        now: datetime,
    ) -> AdoptionRevocation:
        _aware(now)
        payload = {
            "adoption_id": adoption_id,
            "operator_name": operator_name.strip(),
            "reason": reason.strip(),
            "revoked_at": now,
        }
        revocation = AdoptionRevocation(
            revocation_id="FSAK-" + adoption_revocation_fingerprint(payload)[:24],
            **payload,
        )
        existing = await self.session.scalar(
            select(RevocationRow).where(
                RevocationRow.revocation_id == revocation.revocation_id
            )
        )
        if existing is not None:
            return self._revocation_from_row(existing)
        adoption_row = await self._adoption_row(adoption_id)
        if adoption_row is None:
            raise FactorAdoptionRepositoryError("P8L_ADOPTION_NOT_FOUND")
        self._adoption_from_row(adoption_row)
        if await self.list_revocations(adoption_id):
            raise FactorAdoptionRepositoryError("P8L_ADOPTION_ALREADY_REVOKED")
        self.session.add(
            RevocationRow(
                revocation_id=revocation.revocation_id,
                adoption_id=adoption_id,
                operator_name=revocation.operator_name,
                reason=revocation.reason,
                revoked_at=revocation.revoked_at,
                created_at=now,
            )
        )
        await self.session.flush()
        return revocation

    async def resolve_active_adoption(
        self, *, now: datetime
    ) -> ActiveAdoptionResolution:
        _aware(now)
        rows = await self._active_adoption_rows()
        if len(rows) > 1:
            raise FactorAdoptionRepositoryError("P8L_MULTIPLE_ACTIVE_ADOPTIONS")
        if not rows:
            return ActiveAdoptionResolution(
                resolved=False,
                as_of=now,
                reason="P8L_NO_ACTIVE_ADOPTION",
            )
        try:
            adoption = self._adoption_from_row(rows[0])
        except Exception as exc:
            raise FactorAdoptionRepositoryError(
                "P8L_ADOPTION_REPLAY_MISMATCH"
            ) from exc
        return ActiveAdoptionResolution(
            resolved=True,
            as_of=now,
            reason="P8L_ACTIVE_ADOPTION_RESOLVED",
            adoption_id=adoption.adoption_id,
            comparison_id=adoption.comparison_id,
            policy_version=adoption.policy_version,
            policy_fingerprint=adoption.policy_fingerprint,
            adopted_at=adoption.adopted_at,
            order_submission_allowed=False,
        )

    async def list_reviews(self, comparison_id: str) -> list[FactorComparisonReview]:
        rows = (
            await self.session.execute(
                select(ReviewRow)
                .where(ReviewRow.comparison_id == comparison_id)
                .order_by(ReviewRow.reviewed_at, ReviewRow.id)
            )
        ).scalars().all()
        try:
            return [self._review_from_row(row) for row in rows]
        except Exception as exc:
            raise FactorAdoptionRepositoryError("P8L_REVIEW_REPLAY_MISMATCH") from exc

    async def list_adoptions(self, comparison_id: str) -> list[FactorScoringAdoption]:
        rows = (
            await self.session.execute(
                select(AdoptionRow)
                .where(AdoptionRow.comparison_id == comparison_id)
                .order_by(AdoptionRow.adopted_at, AdoptionRow.id)
            )
        ).scalars().all()
        try:
            return [self._adoption_from_row(row) for row in rows]
        except Exception as exc:
            raise FactorAdoptionRepositoryError(
                "P8L_ADOPTION_REPLAY_MISMATCH"
            ) from exc

    async def list_revocations(self, adoption_id: str) -> list[AdoptionRevocation]:
        rows = (
            await self.session.execute(
                select(RevocationRow)
                .where(RevocationRow.adoption_id == adoption_id)
                .order_by(RevocationRow.revoked_at, RevocationRow.id)
            )
        ).scalars().all()
        try:
            return [self._revocation_from_row(row) for row in rows]
        except Exception as exc:
            raise FactorAdoptionRepositoryError(
                "P8L_REVOCATION_REPLAY_MISMATCH"
            ) from exc

    async def _comparison_row(self, comparison_id: str) -> ComparisonRow | None:
        return await self.session.scalar(
            select(ComparisonRow).where(ComparisonRow.comparison_id == comparison_id)
        )

    async def _adoption_row(self, adoption_id: str) -> AdoptionRow | None:
        return await self.session.scalar(
            select(AdoptionRow).where(AdoptionRow.adoption_id == adoption_id)
        )

    async def _active_adoption_rows(self) -> list[AdoptionRow]:
        revoked_ids = select(RevocationRow.adoption_id)
        return list(
            (
                await self.session.execute(
                    select(AdoptionRow)
                    .where(AdoptionRow.adoption_id.not_in(revoked_ids))
                    .order_by(AdoptionRow.adopted_at, AdoptionRow.id)
                )
            ).scalars().all()
        )

    async def _seed_rows(self, comparison_id: str) -> tuple[list[dict], list[str]]:
        rows = (
            await self.session.execute(
                select(SeedRow)
                .where(SeedRow.comparison_id == comparison_id)
                .order_by(SeedRow.seed)
            )
        ).scalars().all()
        return (
            [{key: getattr(row, key) for key in _SEED_KEYS} for row in rows],
            [_instant(row.created_at) for row in rows],
        )

    async def _factor_ic_rows(self, comparison_id: str) -> tuple[list[dict], list[str]]:
        rows = (
            await self.session.execute(
                select(FactorIcRow)
                .where(FactorIcRow.comparison_id == comparison_id)
                .order_by(FactorIcRow.factor_name)
            )
        ).scalars().all()
        return (
            [{key: getattr(row, key) for key in _FACTOR_IC_KEYS} for row in rows],
            [_instant(row.created_at) for row in rows],
        )

    @staticmethod
    def _review_from_row(row: ReviewRow) -> FactorComparisonReview:
        return FactorComparisonReview(
            review_id=row.review_id,
            comparison_id=row.comparison_id,
            operator_name=row.operator_name,
            decision=row.decision,
            reason=row.reason,
            reviewed_at=_as_kst(row.reviewed_at),
        )

    @staticmethod
    def _adoption_from_row(row: AdoptionRow) -> FactorScoringAdoption:
        return FactorScoringAdoption(
            adoption_id=row.adoption_id,
            comparison_id=row.comparison_id,
            policy_version=row.policy_version,
            policy_fingerprint=row.policy_fingerprint,
            policy=policy_from_storage_payload(dict(row.policy_json)),
            operator_name=row.operator_name,
            reason=row.reason,
            adopted_at=_as_kst(row.adopted_at),
        )

    @staticmethod
    def _revocation_from_row(row: RevocationRow) -> AdoptionRevocation:
        return AdoptionRevocation(
            revocation_id=row.revocation_id,
            adoption_id=row.adoption_id,
            operator_name=row.operator_name,
            reason=row.reason,
            revoked_at=_as_kst(row.revoked_at),
        )


def _false_flags(evidence: FactorScoringComparisonEvidence) -> dict[str, bool]:
    return {key: getattr(evidence, key) for key in _FALSE_KEYS}


def _aware(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise FactorAdoptionRepositoryError("P8L_TIME_NOT_AWARE")


def _as_kst(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=KST)
    return value.astimezone(KST)


def _instant(value: datetime) -> str:
    return _as_kst(value).isoformat()


async def resolve_active_adoption(
    repository: FactorAdoptionRepository, *, now: datetime
) -> ActiveAdoptionResolution:
    return await repository.resolve_active_adoption(now=now)


FactorScoringAdoptionRepository = FactorAdoptionRepository
FactorScoringAdoptionRepositoryError = FactorAdoptionRepositoryError
