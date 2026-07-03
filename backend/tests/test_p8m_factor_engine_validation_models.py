from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from backend.portfolio.factor_engine_validation_models import (
    FactorEngineHookConfig,
    FactorInputRow,
    factor_hook_config_fingerprint,
    factor_input_rows_fingerprint,
    factor_scores_fingerprint,
)
from backend.tests.p8m_fixtures import P8M_AS_OF, factor_rows, hook_config


def test_config_fingerprint_roundtrip_and_mismatch():
    config = hook_config()
    fingerprint = factor_hook_config_fingerprint(config)
    revalidated = hook_config(output_fingerprint=fingerprint)
    assert revalidated.output_fingerprint == fingerprint
    with pytest.raises(ValidationError, match="fingerprint mismatch"):
        hook_config(output_fingerprint="f" * 64)


def test_config_requires_backward_compatible_schema():
    with pytest.raises(ValidationError):
        hook_config(require_backward_compatible_schema=False)


def test_input_row_forbids_broker_and_account_fields():
    base = factor_rows(1)[0].model_dump(mode="python")
    for forbidden in ("broker_order_id", "account_no", "hashkey", "raw_payload"):
        payload = dict(base)
        payload[forbidden] = "x"
        with pytest.raises(ValidationError):
            FactorInputRow.model_validate(payload)


def test_input_rows_fingerprint_is_order_independent():
    rows = factor_rows(6)
    assert factor_input_rows_fingerprint(rows) == factor_input_rows_fingerprint(
        list(reversed(rows))
    )


def test_scores_fingerprint_is_deterministic():
    scores = {"100001": Decimal("0.5"), "100000": Decimal("0.25")}
    assert factor_scores_fingerprint(scores) == factor_scores_fingerprint(
        dict(reversed(list(scores.items())))
    )


def test_rows_carry_expected_shape():
    rows = factor_rows(5)
    assert len(rows) == 5
    assert all(row.as_of_date == P8M_AS_OF for row in rows)
    assert all(row.factor_values()["value"] is not None for row in rows)
