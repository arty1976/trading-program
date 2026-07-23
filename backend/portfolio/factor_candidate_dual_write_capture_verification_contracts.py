"""P9X verification contracts for read-only dual-write capture replay."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from backend.portfolio.factor_candidate_canary_contracts import (
    assert_candidate_scoring_canary_payload_safe,
)
from backend.portfolio.factor_candidate_dual_write_capture_verification_models import (
    DUAL_WRITE_CAPTURE_VERIFICATION_FALSE_FLAG_KEYS,
    DualWriteCaptureVerificationEvidence,
    DualWriteCaptureVerificationStatus,
    dual_write_capture_verification_fingerprint,
)


class DualWriteCaptureVerificationContractError(RuntimeError):
    """Raised when P9X evidence violates the verification-only boundary."""


_FALSE_ONLY_FIELDS = set(DUAL_WRITE_CAPTURE_VERIFICATION_FALSE_FLAG_KEYS)


def assert_dual_write_capture_verification_payload_safe(value: Any) -> None:
    try:
        assert_candidate_scoring_canary_payload_safe(value)
        _assert_permissions_false(value)
    except Exception as exc:
        raise DualWriteCaptureVerificationContractError("P9X_UNSAFE_PAYLOAD") from exc


def assert_dual_write_capture_verification_safe(
    evidence: DualWriteCaptureVerificationEvidence,
) -> None:
    try:
        validated = DualWriteCaptureVerificationEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
        assert_dual_write_capture_verification_payload_safe(
            validated.model_dump(mode="json")
        )
    except DualWriteCaptureVerificationContractError:
        raise
    except Exception as exc:
        raise DualWriteCaptureVerificationContractError("P9X_EVIDENCE_UNSAFE") from exc
    if (
        dual_write_capture_verification_fingerprint(evidence)
        != evidence.output_fingerprint
    ):
        raise DualWriteCaptureVerificationContractError(
            "P9X_OUTPUT_FINGERPRINT_MISMATCH"
        )
    if evidence.network_calls or any(
        getattr(evidence, key) for key in DUAL_WRITE_CAPTURE_VERIFICATION_FALSE_FLAG_KEYS
    ):
        raise DualWriteCaptureVerificationContractError("P9X_MUTATION_PATH_VIOLATION")


def assert_dual_write_capture_verified(
    evidence: DualWriteCaptureVerificationEvidence,
) -> None:
    assert_dual_write_capture_verification_safe(evidence)
    if evidence.status is not DualWriteCaptureVerificationStatus.VERIFIED:
        raise DualWriteCaptureVerificationContractError("P9X_NOT_VERIFIED")
    required = (
        evidence.p9w_journal_replayed,
        evidence.p9w_terminal_applied_verified,
        evidence.p9v_authorization_replayed,
        evidence.authorization_valid_at_applied_at,
        evidence.p9u_readiness_verified,
        evidence.p8u_live_state_verified,
        evidence.p8v_artifacts_verified,
        evidence.p8w_capture_verified,
        evidence.capture_manifest_verified,
        evidence.artifact_replay_verified,
    )
    if not all(required):
        raise DualWriteCaptureVerificationContractError("P9X_VERIFICATION_INCOMPLETE")


def _assert_permissions_false(value: Any) -> None:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="python")
    if isinstance(value, dict):
        for key, nested in value.items():
            if str(key) in _FALSE_ONLY_FIELDS and nested is not False:
                raise ValueError(f"P9X permission must be false: {key}")
            _assert_permissions_false(nested)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _assert_permissions_false(item)
