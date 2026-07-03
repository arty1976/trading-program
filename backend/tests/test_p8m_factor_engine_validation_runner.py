from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest

from backend.db.models.kis_factor_scoring import KisFactorScoringAdoptionRecord
from backend.portfolio.factor_engine_validation_models import (
    FactorEngineValidationStatus,
)
from backend.portfolio.factor_engine_validation_runner import (
    FactorEngineValidationError,
    run_factor_engine_validation,
)
from backend.tests.p8m_fixtures import (
    P8M_AS_OF,
    P8M_NOW,
    factor_rows,
    hook_config,
    make_active_adoption,
)


@pytest.mark.asyncio
async def test_flag_off_uses_legacy_and_is_deterministic():
    rows = factor_rows(8)
    first = await run_factor_engine_validation(hook_config(), rows, now=P8M_NOW)
    second = await run_factor_engine_validation(hook_config(), rows, now=P8M_NOW)
    assert first.status is FactorEngineValidationStatus.LEGACY_USED
    assert first.output_fingerprint == second.output_fingerprint
    assert first.legacy_output_fingerprint == second.legacy_output_fingerprint
    assert first.adopted_output_fingerprint is None
    assert "P8M_LEGACY_FACTOR_ENGINE_USED" in first.reason_codes


@pytest.mark.asyncio
async def test_flag_on_with_active_adoption_is_validated(p8m_database):
    async with p8m_database["factory"]() as session:
        adoption = await make_active_adoption(session)
        evidence = await run_factor_engine_validation(
            hook_config(apply_active_adoption=True),
            factor_rows(8),
            session=session,
            now=P8M_NOW,
        )
    assert evidence.status is FactorEngineValidationStatus.ADOPTION_VALIDATED
    assert evidence.adoption_id == adoption.adoption_id
    assert evidence.policy_fingerprint == adoption.policy_fingerprint
    assert evidence.schema_compatible is True
    assert Decimal("0") <= evidence.min_score <= evidence.max_score <= Decimal("1")
    assert evidence.rank_correlation_legacy_vs_adopted is not None
    assert evidence.changed_symbol_count is not None


@pytest.mark.asyncio
async def test_no_active_adoption_is_not_ready(p8m_database):
    async with p8m_database["factory"]() as session:
        evidence = await run_factor_engine_validation(
            hook_config(apply_active_adoption=True),
            factor_rows(8),
            session=session,
            now=P8M_NOW,
        )
    assert evidence.status is FactorEngineValidationStatus.NOT_READY
    assert "P8M_NO_ACTIVE_ADOPTION" in evidence.reason_codes


@pytest.mark.asyncio
async def test_multiple_active_adoptions_fail(p8m_database):
    async with p8m_database["factory"]() as session:
        adoption = await make_active_adoption(session)
        # Bypass the repository guard: INSERT a second unrevoked adoption row
        # directly (active = unrevoked rows; there is no active flag column).
        session.add(
            KisFactorScoringAdoptionRecord(
                adoption_id="FSA-" + "1" * 24,
                comparison_id=adoption.comparison_id,
                policy_version=adoption.policy_version,
                policy_fingerprint=adoption.policy_fingerprint,
                policy_json=adoption.policy.model_dump(mode="json"),
                operator_name="mallory",
                reason="illegal second active adoption",
                adopted_at=P8M_NOW,
                created_at=P8M_NOW,
            )
        )
        await session.flush()
        evidence = await run_factor_engine_validation(
            hook_config(apply_active_adoption=True),
            factor_rows(8),
            session=session,
            now=P8M_NOW,
        )
    assert evidence.status is FactorEngineValidationStatus.FAIL
    assert "P8M_MULTIPLE_ACTIVE_ADOPTIONS" in evidence.reason_codes


@pytest.mark.asyncio
async def test_revoked_only_adoption_is_not_ready(p8m_database):
    from backend.backtest.factor_adoption_repository import FactorAdoptionRepository

    async with p8m_database["factory"]() as session:
        adoption = await make_active_adoption(session)
        await FactorAdoptionRepository(session).record_revocation(
            adoption.adoption_id,
            operator_name="alice",
            reason="rollback",
            now=P8M_NOW,
        )
        evidence = await run_factor_engine_validation(
            hook_config(apply_active_adoption=True),
            factor_rows(8),
            session=session,
            now=P8M_NOW,
        )
        assert evidence.status is FactorEngineValidationStatus.NOT_READY
        # Explicit expectation on the revoked adoption escalates to FAIL.
        expected = await run_factor_engine_validation(
            hook_config(
                apply_active_adoption=True,
                expected_adoption_id=adoption.adoption_id,
            ),
            factor_rows(8),
            session=session,
            now=P8M_NOW,
        )
    assert expected.status is FactorEngineValidationStatus.FAIL
    assert "P8M_EXPECTED_ADOPTION_NOT_ACTIVE" in expected.reason_codes


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "rows_kwargs, code",
    [
        ({"count": 3}, "P8M_MIN_CROSS_SECTION"),
        ({"count": 8, "flow": None}, "P8M_FACTOR_FIELD_MISSING"),
        (
            {"count": 8, "as_of_date": date(2026, 7, 4)},
            "P8M_AS_OF_DATE_MISMATCH",
        ),
    ],
)
async def test_input_failures_fail_closed(rows_kwargs, code):
    count = rows_kwargs.pop("count")
    rows = factor_rows(count, **rows_kwargs)
    evidence = await run_factor_engine_validation(hook_config(), rows, now=P8M_NOW)
    assert evidence.status is FactorEngineValidationStatus.FAIL
    assert code in evidence.reason_codes


@pytest.mark.asyncio
async def test_duplicate_symbol_fails_closed():
    rows = factor_rows(6)
    rows.append(rows[0])
    evidence = await run_factor_engine_validation(hook_config(), rows, now=P8M_NOW)
    assert evidence.status is FactorEngineValidationStatus.FAIL
    assert "P8M_DUPLICATE_SYMBOL" in evidence.reason_codes


@pytest.mark.asyncio
async def test_changed_symbol_count_uses_ordinal_tie_rule(p8m_database):
    # Two symbols with identical raw values tie on score; the ordinal
    # (-score, symbol) rank breaks the tie identically on both sides, so a
    # same-scores comparison must report zero changed symbols.
    from backend.portfolio.factor_engine_validation_runner import _ordinal_ranks

    tied = {"100001": Decimal("0.5"), "100000": Decimal("0.5"), "100002": Decimal("0.9")}
    ranks = _ordinal_ranks(tied)
    assert ranks == {"100002": 1, "100000": 2, "100001": 3}


@pytest.mark.asyncio
async def test_flag_on_without_session_is_invalid():
    with pytest.raises(FactorEngineValidationError, match="DB_SESSION_REQUIRED"):
        await run_factor_engine_validation(
            hook_config(apply_active_adoption=True), factor_rows(8), now=P8M_NOW
        )


@pytest.mark.asyncio
async def test_local_db_snapshot_mode_not_supported():
    with pytest.raises(FactorEngineValidationError, match="INPUT_MODE_NOT_SUPPORTED"):
        await run_factor_engine_validation(
            hook_config(input_mode="LOCAL_DB_SNAPSHOT"), factor_rows(8), now=P8M_NOW
        )
