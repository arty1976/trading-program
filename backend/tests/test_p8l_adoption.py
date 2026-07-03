from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import update

from backend.backtest.factor_adoption_models import policy_storage_payload
from backend.backtest.factor_adoption_repository import (
    FactorAdoptionRepository,
    FactorAdoptionRepositoryError,
)
from backend.db.models.kis_factor_scoring import KisFactorScoringAdoptionRecord
from backend.tests.p8l_fixtures import P8L_NOW, improved_evidence


async def _approved_repository(session):
    evidence = improved_evidence()
    repository = FactorAdoptionRepository(session)
    await repository.record_comparison(evidence, now=P8L_NOW)
    await repository.record_review(
        evidence.comparison_id,
        operator_name="alice",
        decision="APPROVED",
        reason="verified",
        now=P8L_NOW,
    )
    return repository, evidence


@pytest.mark.asyncio
async def test_non_candidate_cannot_be_adopted(p8l_database):
    evidence = improved_evidence()
    async with p8l_database["factory"]() as session:
        repository = FactorAdoptionRepository(session)
        await repository.record_comparison(evidence, now=P8L_NOW)
        with pytest.raises(Exception, match="P8L_NOT_ADOPTION_CANDIDATE"):
            await repository.record_adoption(
                evidence.comparison_id,
                operator_name="alice",
                reason="too early",
                now=P8L_NOW,
            )


@pytest.mark.asyncio
async def test_adopt_active_duplicate_revoke_and_readopt(p8l_database):
    async with p8l_database["factory"]() as session:
        repository, evidence = await _approved_repository(session)
        kwargs = {
            "operator_name": "alice",
            "reason": "adopt approved policy",
            "now": P8L_NOW,
        }
        adoption = await repository.record_adoption(evidence.comparison_id, **kwargs)
        assert await repository.record_adoption(evidence.comparison_id, **kwargs) == adoption

        active = await repository.resolve_active_adoption(now=P8L_NOW)
        assert active.resolved is True
        assert active.policy_fingerprint == evidence.improved_policy_fingerprint
        with pytest.raises(
            FactorAdoptionRepositoryError, match="P8L_ACTIVE_ADOPTION_EXISTS"
        ):
            await repository.record_adoption(
                evidence.comparison_id,
                operator_name="bob",
                reason="duplicate active adoption",
                now=P8L_NOW + timedelta(minutes=1),
            )

        revoke_kwargs = {
            "operator_name": "alice",
            "reason": "rotate adoption",
            "now": P8L_NOW + timedelta(minutes=2),
        }
        revoked = await repository.record_revocation(adoption.adoption_id, **revoke_kwargs)
        assert await repository.record_revocation(
            adoption.adoption_id, **revoke_kwargs
        ) == revoked
        assert (
            await repository.resolve_active_adoption(
                now=P8L_NOW + timedelta(minutes=3)
            )
        ).resolved is False

        replacement = await repository.record_adoption(
            evidence.comparison_id,
            operator_name="bob",
            reason="adopt after revocation",
            now=P8L_NOW + timedelta(minutes=4),
        )
        assert replacement.adoption_id != adoption.adoption_id
        assert (
            await repository.resolve_active_adoption(
                now=P8L_NOW + timedelta(minutes=5)
            )
        ).adoption_id == replacement.adoption_id


@pytest.mark.asyncio
async def test_adoption_policy_json_tamper_fails_replay(p8l_database):
    async with p8l_database["factory"]() as session:
        repository, evidence = await _approved_repository(session)
        adoption = await repository.record_adoption(
            evidence.comparison_id,
            operator_name="alice",
            reason="adopt",
            now=P8L_NOW,
        )
        payload = policy_storage_payload(adoption.policy)
        payload["policy_version"] = "tampered.v1"
        await session.execute(
            update(KisFactorScoringAdoptionRecord)
            .where(KisFactorScoringAdoptionRecord.adoption_id == adoption.adoption_id)
            .values(policy_json=payload)
        )
        with pytest.raises(
            FactorAdoptionRepositoryError, match="P8L_ADOPTION_REPLAY_MISMATCH"
        ):
            await repository.resolve_active_adoption(now=P8L_NOW)


@pytest.mark.asyncio
async def test_multiple_active_adoptions_fail_closed(p8l_database):
    async with p8l_database["factory"]() as session:
        repository, evidence = await _approved_repository(session)
        first = await repository.record_adoption(
            evidence.comparison_id,
            operator_name="alice",
            reason="first",
            now=P8L_NOW,
        )
        session.add(
            KisFactorScoringAdoptionRecord(
                adoption_id="FSA-" + "f" * 24,
                comparison_id=evidence.comparison_id,
                policy_version=first.policy_version,
                policy_fingerprint=first.policy_fingerprint,
                policy_json=policy_storage_payload(first.policy),
                operator_name="corruptor",
                reason="simulated corrupt duplicate",
                adopted_at=P8L_NOW + timedelta(minutes=1),
                created_at=P8L_NOW + timedelta(minutes=1),
            )
        )
        await session.flush()
        with pytest.raises(
            FactorAdoptionRepositoryError, match="P8L_MULTIPLE_ACTIVE_ADOPTIONS"
        ):
            await repository.resolve_active_adoption(now=P8L_NOW)
